"""模型请求、流式响应和适配器协议。"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from stone_agent.context.budget import ContextBudget
from stone_agent.messages import ContentBlock, HistoryItem

FinishKind = Literal["stop", "error", "max-tokens"]
ErrorKind = Literal[
    "unknown", "timeout", "connection", "rate_limit", "server",
    "authentication", "permission", "quota", "invalid_request", "invalid_response", "configuration",
]


@dataclass(frozen=True)
class Finish:
    kind: FinishKind
    detail: str = ""
    error_kind: ErrorKind = "unknown"
    status_code: int | None = None
    retry_after: float | None = None


@dataclass(frozen=True)
class TokenUsage:
    input_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class StreamChunk:
    block: ContentBlock | None = None
    finish: Finish | None = None
    reasoning_content: str | None = field(default=None, repr=False)
    usage: TokenUsage | None = None


@dataclass(frozen=True)
class LlmRequest:
    provider: str
    model: str
    system: str
    tools: tuple[dict[str, Any], ...]
    messages: tuple[HistoryItem, ...]
    max_output_tokens: int | None = None


@dataclass
class PreparedLlmCall:
    provider: str
    model: str
    context_budget: ContextBudget | None = field(default=None, kw_only=True)

    def stream(self, request: LlmRequest) -> Iterator[StreamChunk]:
        raise NotImplementedError


class LanguageModel(Protocol):
    provider: str
    model: str

    def prepare(self) -> PreparedLlmCall:
        """绑定适配器。取消若发生在这里，系统消息和用户消息都还没提交。"""

    def stream(self, request: LlmRequest) -> Iterator[StreamChunk]:
        """直接执行一次流式请求。循环通过 prepare 返回的对象调用 stream。"""
