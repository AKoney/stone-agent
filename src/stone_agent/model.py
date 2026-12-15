"""模型适配器 seam。循环只依赖 ``stream``，不关心提供方。"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from stone_agent.messages import AssistantMessage, ContentBlock, SystemMessage, UserMessage

HistoryItem = SystemMessage | UserMessage | AssistantMessage | tuple[str, str, str]
FinishKind = Literal["stop", "error", "max-tokens"]


@dataclass(frozen=True)
class Finish:
    kind: FinishKind
    detail: str = ""


@dataclass(frozen=True)
class StreamChunk:
    block: ContentBlock | None = None
    finish: Finish | None = None
    reasoning_content: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class LlmRequest:
    provider: str
    model: str
    system: str
    tools: tuple[dict[str, Any], ...]
    messages: tuple[HistoryItem, ...]


@dataclass
class PreparedLlmCall:
    provider: str
    model: str

    def stream(self, request: LlmRequest) -> Iterator[StreamChunk]:
        raise NotImplementedError


class LanguageModel(Protocol):
    provider: str
    model: str

    def prepare(self) -> PreparedLlmCall:
        """绑定适配器。取消若发生在这里，系统消息和用户消息都还没提交。"""

    def stream(self, request: LlmRequest) -> Iterator[StreamChunk]:
        """没有 ``prepare`` 覆盖时，循环走这个默认流。"""


@dataclass
class ScriptedModel:
    """按已经看见的工具结果切换回复，用来离线走通循环。"""

    provider: str = "scripted"
    model: str = "scripted-chat"
    script: list[list[StreamChunk]] = field(default_factory=list)
    _cursor: int = 0

    def prepare(self) -> PreparedLlmCall:
        return _ScriptedCall(self)

    def stream(self, request: LlmRequest) -> Iterator[StreamChunk]:
        if self._cursor >= len(self.script):
            yield StreamChunk(finish=Finish("error", "script exhausted"))
            return
        chunks = self.script[self._cursor]
        self._cursor += 1
        yield from chunks


@dataclass
class _ScriptedCall(PreparedLlmCall):
    owner: ScriptedModel

    def __init__(self, owner: ScriptedModel) -> None:
        self.owner = owner
        super().__init__(provider=owner.provider, model=owner.model)

    def stream(self, request: LlmRequest) -> Iterator[StreamChunk]:
        return self.owner.stream(request)
