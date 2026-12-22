"""按预设顺序返回响应的离线适配器。"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field

from stone_agent.providers.base import Finish, LlmRequest, PreparedLlmCall, StreamChunk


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
