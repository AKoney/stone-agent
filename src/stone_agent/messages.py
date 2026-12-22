"""模型、工具与会话共用的消息类型。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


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


class IdFactory:
    def __init__(self, initial_serial: int = 0) -> None:
        self._serial = initial_serial

    def next(self, prefix: str) -> str:
        self._serial += 1
        return f"{prefix}-{self._serial}"
