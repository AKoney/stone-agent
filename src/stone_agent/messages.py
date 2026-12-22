"""模型和工具共用的消息类型。旧的会话导入按需转发到 session。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from stone_agent.session import (
        SessionEvent, SessionLog, SessionObserver, SessionProjectionState, SessionWriter,
        apply_session_event, decode_event, encode_event, event_from_json, event_to_json, fold_session_state,
    )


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


def __getattr__(name: str) -> Any:
    if name.startswith("_"):
        raise AttributeError(name)
    from stone_agent import session

    if name in session.__all__:
        return getattr(session, name)
    raise AttributeError(name)
