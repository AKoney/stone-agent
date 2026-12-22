"""按步骤组装运行环境，按请求生成不受后续事件追加影响的历史快照。"""

from collections.abc import Iterable
from dataclasses import dataclass

from stone_agent.messages import HistoryItem, ModelSelection, UserMessage
from stone_agent.providers.base import LlmRequest, PreparedLlmCall


@dataclass
class AssembledPrompt:
    instructions: str
    tools: tuple[dict, ...]
    runtime_context: UserMessage | None


def assemble_prompt(
    instructions: str,
    tools: Iterable[dict],
    selection: ModelSelection,
    context_id: str,
) -> AssembledPrompt:
    runtime = UserMessage(
        id=context_id,
        text=f"当前模型：{selection.provider}/{selection.model}",
        source="runtime-context",
    )
    return AssembledPrompt(instructions, tuple(tools), runtime)


def freeze_request(
    prompt: AssembledPrompt, prepared: PreparedLlmCall, history: Iterable[HistoryItem],
    *, max_output_tokens: int | None = None,
) -> LlmRequest:
    return LlmRequest(
        provider=prepared.provider,
        model=prepared.model,
        system=prompt.instructions,
        tools=prompt.tools,
        messages=tuple(history),
        max_output_tokens=max_output_tokens,
    )
