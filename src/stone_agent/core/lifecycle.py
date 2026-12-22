"""步骤准入、模型选择与轮次收尾的 Hook 数据。"""

from dataclasses import dataclass, field
from typing import Literal

from stone_agent.context.builder import AssembledPrompt
from stone_agent.core.cancellation import CancelToken
from stone_agent.core.inbox import Inbox
from stone_agent.messages import ModelSelection, UserMessage

PreStepKind = Literal["enter", "reject"]


@dataclass
class PreStepPayload:
    messages: list[UserMessage]
    turn: int
    step: int
    selection: ModelSelection


@dataclass(frozen=True)
class PreStepDecision:
    kind: PreStepKind
    messages: tuple[UserMessage, ...] = ()
    reason: str = ""


@dataclass
class RequestPayload:
    turn: int
    step: int
    selection: ModelSelection


@dataclass
class TurnStoppingPayload:
    turn: int
    inbox: Inbox


@dataclass
class EnteredStep:
    messages: tuple[UserMessage, ...]
    prompt: AssembledPrompt
    selection: ModelSelection


@dataclass
class TurnPhase:
    turn: int = 0
    step: int = 0
    cancel: CancelToken = field(default_factory=CancelToken)
