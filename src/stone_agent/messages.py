"""模型可见的消息和会话事件。

会话日志是模型所见内容的唯一来源。请求发出前，先把系统消息和用户消息写入日志，
再从日志推导冻结历史。失败的流式尝试记为 ``assistant/attempt``，不进入历史。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


def _new_id(prefix: str, serial: int) -> str:
    return f"{prefix}-{serial}"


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


@dataclass(frozen=True)
class ModelSelection:
    provider: str
    model: str


TurnEndKind = Literal["completed", "blocked", "error", "aborted", "max-tokens"]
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


class SessionLog:
    """只追加的会话日志。``derive_messages`` 从中投影模型历史。"""

    def __init__(self) -> None:
        self.events: list[SessionEvent] = []

    def append(self, type: str, **data: Any) -> SessionEvent:
        event = SessionEvent(seq=len(self.events) + 1, type=type, data=data)
        self.events.append(event)
        return event

    def derive_messages(self) -> list[SystemMessage | UserMessage | AssistantMessage | tuple[str, str, str]]:
        """投影模型历史。``assistant/attempt`` 和轮次边界事件不进入请求。"""
        history: list[SystemMessage | UserMessage | AssistantMessage | tuple[str, str, str]] = []
        for event in self.events:
            if event.type == "system/message":
                history.append(event.data["message"])
            elif event.type == "user/message":
                history.append(event.data["message"])
            elif event.type == "assistant/message":
                history.append(event.data["message"])
            elif event.type == "tool/result":
                history.append((event.data["call_id"], event.data["name"], event.data["output"]))
        return history


class IdFactory:
    def __init__(self) -> None:
        self._serial = 0

    def next(self, prefix: str) -> str:
        self._serial += 1
        return _new_id(prefix, self._serial)
