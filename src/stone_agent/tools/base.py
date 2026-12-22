"""工具定义、调用参数、结果与批次。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from stone_agent.messages import UserMessage

ToolBody = Callable[[dict[str, Any]], "ToolOutcome"]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    run: ToolBody


@dataclass
class ToolOutcome:
    output: str
    concludes_turn: bool = False
    additional_contexts: list[UserMessage] = field(default_factory=list)
    is_error: bool = False


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class PreparedCall:
    call: ToolCall
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ToolBatchResult:
    concluded: bool
    additional_contexts: tuple[UserMessage, ...]
