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


HistoryItem = SystemMessage | UserMessage | AssistantMessage | tuple[str, str, str]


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
    """只追加的会话日志。写入事件时同步维护模型历史，避免每一步重扫日志。"""

    def __init__(self) -> None:
        self.events: list[SessionEvent] = []
        self._history: list[HistoryItem] = []

    def append(self, type: str, **data: Any) -> SessionEvent:
        event = SessionEvent(seq=len(self.events) + 1, type=type, data=data)
        if type in ("system/message", "user/message", "assistant/message"):
            self._history.append(data["message"])
        elif type == "tool/result":
            self._history.append((data["call_id"], data["name"], data["output"]))
        self.events.append(event)
        return event

    def derive_messages(self) -> list[HistoryItem]:
        """返回独立的历史列表。``assistant/attempt`` 和轮次边界事件不进入请求。"""
        return self._history.copy()


class IdFactory:
    def __init__(self) -> None:
        self._serial = 0

    def next(self, prefix: str) -> str:
        self._serial += 1
        return _new_id(prefix, self._serial)
