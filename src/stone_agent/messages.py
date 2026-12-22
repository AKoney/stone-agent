"""模型可见的消息、会话事件与状态回放。

会话日志是模型所见内容的唯一来源。请求发出前，先把系统消息和用户消息写入日志，
再从日志推导冻结历史。失败的流式尝试记为 ``assistant/attempt``，不进入历史。
队列变化也会作为 ``agent/inbox/spliced`` 事件记录在日志中，使实时执行与回放共用
同一套投影逻辑。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
import json
from pathlib import Path
from threading import RLock
from typing import Any, Literal, Protocol

from stone_agent.inbox import InboxProjectionState, apply_inbox_event


def _new_id(prefix: str, serial: int) -> str:
    return f"{prefix}-{serial}"


def _parse_id_serial(value: str) -> int:
    _, sep, suffix = value.rpartition("-")
    if sep and suffix.isdigit():
        return int(suffix)
    return 0


@dataclass(frozen=True)
class TextBlock:
    text: str
    type: Literal["text"] = "text"


@dataclass(frozen=True)
class ToolCallBlock:
    id: str
    name: str
    arguments: dict[str, Any]
    type: Literal["tool-call"] = "tool-call"


ContentBlock = TextBlock | ToolCallBlock


@dataclass(frozen=True)
class UserMessage:
    id: str
    text: str
    source: Literal["user", "runtime-context", "tool-context"] = "user"


@dataclass(frozen=True)
class SystemMessage:
    text: str


@dataclass(frozen=True)
class AssistantMessage:
    content: tuple[ContentBlock, ...]
    provider: str
    model: str
    reasoning_content: str | None = field(default=None, repr=False)


HistoryItem = SystemMessage | UserMessage | AssistantMessage | tuple[str, str, str]


@dataclass(frozen=True)
class ModelSelection:
    provider: str
    model: str


TurnEndKind = Literal["completed", "blocked", "error", "aborted", "max-tokens", "interrupted"]
StepEndKind = Literal["completed", "max-tokens"]


@dataclass(frozen=True)
class TurnEnd:
    kind: TurnEndKind
    detail: str = ""


@dataclass(frozen=True)
class StepEnd:
    kind: StepEndKind


@dataclass(frozen=True)
class SessionEvent:
    seq: int
    type: str
    data: dict[str, Any] = field(default_factory=dict)

    @property
    def input_messages(self) -> tuple[UserMessage, ...]:
        """统一读取旧版逐条消息和新版批量提交的模型输入。"""
        if self.type == "user/message":
            return (self.data["message"],)
        if self.type == "step/input-committed":
            return self.data["messages"]
        return ()


def _encode_block(block: ContentBlock) -> dict[str, Any]:
    if isinstance(block, TextBlock):
        return {"type": "text", "text": block.text}
    if isinstance(block, ToolCallBlock):
        return {
            "type": "tool-call",
            "id": block.id,
            "name": block.name,
            "arguments": block.arguments,
        }
    raise TypeError(f"unsupported content block: {type(block).__name__}")


def _decode_block(raw: Any) -> ContentBlock:
    if not isinstance(raw, dict):
        raise ValueError("content block must be an object")
    kind = raw.get("type")
    if kind == "text":
        text = raw.get("text")
        if not isinstance(text, str):
            raise ValueError("text block requires string text")
        return TextBlock(text=text)
    if kind == "tool-call":
        call_id = raw.get("id")
        name = raw.get("name")
        arguments = raw.get("arguments")
        if not isinstance(call_id, str) or not isinstance(name, str) or not isinstance(arguments, dict):
            raise ValueError("tool-call block requires id, name, and arguments object")
        return ToolCallBlock(id=call_id, name=name, arguments=arguments)
    raise ValueError(f"unknown content block type: {kind!r}")


def _encode_user_message(message: UserMessage) -> dict[str, Any]:
    return {"id": message.id, "text": message.text, "source": message.source}


def _decode_user_message(raw: Any) -> UserMessage:
    if isinstance(raw, UserMessage):
        return raw
    if not isinstance(raw, dict):
        raise ValueError("user message must be an object")
    msg_id = raw.get("id")
    text = raw.get("text")
    source = raw.get("source", "user")
    if not isinstance(msg_id, str) or not isinstance(text, str):
        raise ValueError("user message requires string id and text")
    if source not in ("user", "runtime-context", "tool-context"):
        raise ValueError(f"invalid user message source: {source!r}")
    return UserMessage(id=msg_id, text=text, source=source)


def _encode_system_message(message: SystemMessage) -> dict[str, Any]:
    return {"text": message.text}


def _decode_system_message(raw: Any) -> SystemMessage:
    if isinstance(raw, SystemMessage):
        return raw
    if not isinstance(raw, dict) or not isinstance(raw.get("text"), str):
        raise ValueError("system message requires string text")
    return SystemMessage(text=raw["text"])


def _encode_assistant_message(message: AssistantMessage) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "content": [_encode_block(block) for block in message.content],
        "provider": message.provider,
        "model": message.model,
    }
    if message.reasoning_content is not None:
        payload["reasoning_content"] = message.reasoning_content
    return payload


def _decode_assistant_message(raw: Any) -> AssistantMessage:
    if isinstance(raw, AssistantMessage):
        return raw
    if not isinstance(raw, dict):
        raise ValueError("assistant message must be an object")
    content_raw = raw.get("content")
    provider = raw.get("provider")
    model = raw.get("model")
    reasoning_content = raw.get("reasoning_content")
    if not isinstance(content_raw, list) or not isinstance(provider, str) or not isinstance(model, str):
        raise ValueError("assistant message requires content, provider, and model")
    if reasoning_content is not None and not isinstance(reasoning_content, str):
        raise ValueError("reasoning_content must be a string or null")
    return AssistantMessage(
        content=tuple(_decode_block(item) for item in content_raw),
        provider=provider,
        model=model,
        reasoning_content=reasoning_content,
    )


def encode_event(event: SessionEvent) -> dict[str, Any]:
    """将 SessionEvent 编码为纯 JSON 可序列化字典。"""
    data = dict(event.data)
    if event.type == "system/message":
        data["message"] = _encode_system_message(data["message"])
    elif event.type == "user/message":
        data["message"] = _encode_user_message(data["message"])
    elif event.type in ("step/input-committed", "agent/inbox/settled"):
        data["claimed_ids"] = list(data["claimed_ids"])
        if event.type == "step/input-committed":
            data["messages"] = [_encode_user_message(item) for item in data["messages"]]
    elif event.type == "assistant/message":
        data["message"] = _encode_assistant_message(data["message"])
    elif event.type == "agent/inbox/spliced":
        data["inserted"] = [_encode_user_message(item) for item in data.get("inserted", ())]
    return {"seq": event.seq, "type": event.type, "data": data}


def decode_event(raw: Any) -> SessionEvent:
    """从 JSON 字典解码并校验 SessionEvent。"""
    if not isinstance(raw, dict):
        raise ValueError("session event must be a JSON object")
    seq = raw.get("seq")
    event_type = raw.get("type")
    data_raw = raw.get("data", {})
    if type(seq) is not int or seq < 1:
        raise ValueError("session event seq must be a positive integer")
    if not isinstance(event_type, str) or not event_type:
        raise ValueError("session event type must be a non-empty string")
    if not isinstance(data_raw, dict):
        raise ValueError("session event data must be an object")

    data = dict(data_raw)
    if event_type in ("turn/start", "turn/end", "step/start", "step/end", "step/input-committed"):
        if type(data.get("turn")) is not int or data["turn"] < 1:
            raise ValueError(f"{event_type} requires a positive turn number")
        if event_type.startswith("step/") and (type(data.get("step")) is not int or data["step"] < 1):
            raise ValueError(f"{event_type} requires a positive step number")
    if event_type in ("tool/call", "tool/result"):
        if not all(isinstance(data.get(key), str) for key in ("call_id", "name")):
            raise ValueError(f"{event_type} requires a call ID and tool name")
        if event_type == "tool/result" and not isinstance(data.get("output"), str):
            raise ValueError("tool/result requires string output")
    if event_type == "system/message":
        data["message"] = _decode_system_message(data.get("message"))
    elif event_type == "user/message":
        data["message"] = _decode_user_message(data.get("message"))
    elif event_type in ("step/input-committed", "agent/inbox/settled"):
        ids = data.get("claimed_ids")
        if not isinstance(ids, list) or not all(isinstance(item, str) for item in ids):
            raise ValueError("claimed_ids must be a list of message IDs")
        data["claimed_ids"] = tuple(ids)
        if event_type == "step/input-committed":
            if not isinstance(data.get("messages"), list):
                raise ValueError("step/input-committed requires a list of messages")
            data["messages"] = tuple(_decode_user_message(item) for item in data["messages"])
        elif data.get("outcome") not in ("consumed", "rejected", "empty-enter", "canceled", "review"):
            raise ValueError("invalid claim outcome")
        elif data["outcome"] == "review":
            originals = data.get("originals")
            if not isinstance(originals, list) or len(originals) != len(ids) or not all(isinstance(s, str) for s in originals):
                raise ValueError("review requires original text for each claim")
    elif event_type == "assistant/message":
        data["message"] = _decode_assistant_message(data.get("message"))
    elif event_type == "agent/inbox/spliced":
        inserted_raw = data.get("inserted", [])
        if not isinstance(inserted_raw, list):
            raise ValueError("agent/inbox/spliced inserted must be a list")
        data["inserted"] = tuple(_decode_user_message(item) for item in inserted_raw)
    return SessionEvent(seq=seq, type=event_type, data=data)


def event_to_json(event: SessionEvent) -> str:
    return json.dumps(encode_event(event), ensure_ascii=False)


def event_from_json(line: str) -> SessionEvent:
    return decode_event(json.loads(line))


@dataclass
class SessionProjectionState:
    """由事件流折叠出的会话状态，用于实时更新与无模型回放。"""

    history: list[HistoryItem] = field(default_factory=list)
    last_turn: int = 0
    system_committed: bool = False
    max_id_serial: int = 0


def fold_session_state(events: Iterable[SessionEvent]) -> SessionProjectionState:
    state = SessionProjectionState()
    for index, event in enumerate(events, 1):
        if event.seq != index:
            raise ValueError(f"session event seq mismatch at index {index}: got {event.seq}")
        apply_session_event(state, event)
    return state


def apply_session_event(state: SessionProjectionState, event: SessionEvent) -> None:
    event_type = event.type
    data = event.data
    if event_type == "turn/start":
        turn = data.get("turn")
        if type(turn) is int and turn > state.last_turn:
            state.last_turn = turn
    elif event_type == "system/message":
        state.history.append(data["message"])
        state.system_committed = True
    elif event_type in ("user/message", "step/input-committed"):
        for message in event.input_messages:
            state.history.append(message)
            state.max_id_serial = max(state.max_id_serial, _parse_id_serial(message.id))
    elif event_type == "assistant/message":
        state.history.append(data["message"])
    elif event_type == "tool/result":
        state.history.append((data["call_id"], data["name"], data["output"]))
    elif event_type == "agent/inbox/spliced":
        for message in data.get("inserted", ()):
            state.max_id_serial = max(state.max_id_serial, _parse_id_serial(message.id))


SessionObserver = Callable[[SessionEvent], None]


class SessionWriter(Protocol):
    path: Path

    def write(self, event: SessionEvent) -> None: ...

    def close(self) -> None: ...


class SessionLog:
    """只追加的会话日志。写入事件时同步投影模型历史并通知观察者。"""

    def __init__(self, events: Iterable[SessionEvent] = (), *, writer: SessionWriter | None = None) -> None:
        self.events: list[SessionEvent] = []
        self._state = SessionProjectionState()
        self.inbox_state = InboxProjectionState()
        self._lock = RLock()
        self._writer = writer
        self._closed = False
        self._observers: list[SessionObserver] = []
        for event in events:
            expected = len(self.events) + 1
            if event.seq != expected:
                raise ValueError(f"session event seq mismatch: expected {expected}, got {event.seq}")
            apply_session_event(self._state, event)
            apply_inbox_event(self.inbox_state, event)
            self.events.append(event)

    @classmethod
    def from_events(cls, events: Iterable[SessionEvent]) -> SessionLog:
        return cls(events)

    def subscribe(self, observer: SessionObserver) -> Callable[[], None]:
        self._observers.append(observer)

        def unsubscribe() -> None:
            if observer in self._observers:
                self._observers.remove(observer)

        return unsubscribe

    @property
    def last_turn(self) -> int:
        return self._state.last_turn

    @property
    def system_committed(self) -> bool:
        return self._state.system_committed

    @property
    def max_id_serial(self) -> int:
        return self._state.max_id_serial

    @property
    def closed(self) -> bool:
        return self._closed

    def writes_to(self, path: Path) -> bool:
        return not self.closed and self._writer is not None and self._writer.path == path

    def close(self) -> None:
        with self._lock:
            if not self._closed:
                self._closed = True
                if self._writer is not None:
                    self._writer.close()

    def append(self, type: str, **data: Any) -> SessionEvent:
        with self._lock:
            if self.closed:
                raise RuntimeError("会话已关闭或只读，请重新打开会话")
            event = SessionEvent(seq=len(self.events) + 1, type=type, data=data)
            # 先计算本次变化，避免写失败时污染历史或队列，也无需复制整个历史。
            delta = replace(self._state, history=[])
            inbox = replace(self.inbox_state)
            apply_session_event(delta, event)
            apply_inbox_event(inbox, event)
            if self._writer is not None:
                try:
                    self._writer.write(event)
                except BaseException:
                    self.close()
                    raise
            self._state.history.extend(delta.history)
            delta.history = self._state.history
            self._state = delta
            self.inbox_state = inbox
            self.events.append(event)
            for observer in tuple(self._observers):
                observer(event)
            return event

    def derive_messages(self) -> list[HistoryItem]:
        """返回独立的历史列表。``assistant/attempt`` 和轮次边界事件不进入请求。"""
        return self._state.history.copy()

    def to_jsonl(self) -> str:
        return "\n".join(event_to_json(event) for event in self.events) + ("\n" if self.events else "")

    @classmethod
    def from_jsonl(cls, content: str) -> SessionLog:
        events = [event_from_json(line) for line in content.split("\n") if line.strip()]
        return cls(events)


class IdFactory:
    def __init__(self, initial_serial: int = 0) -> None:
        self._serial = initial_serial

    def next(self, prefix: str) -> str:
        self._serial += 1
        return _new_id(prefix, self._serial)
