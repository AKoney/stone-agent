"""从原始历史生成一次性的请求视图。摘录不进入会话历史，也不需要模型调用。"""

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, replace

from stone_agent.context.token_meter import TokenMeter, count_input
from stone_agent.messages import (
    AssistantMessage, HistoryItem, SystemMessage, TextBlock, ToolCallBlock, UserMessage,
)
from stone_agent.providers.base import LlmRequest


@dataclass(frozen=True)
class CompactionResult:
    request: LlmRequest
    input_tokens: int
    source_ranges: tuple[tuple[int, int], ...] = ()
    trimmed_results: tuple[int, ...] = ()
    brief: bool = False


def _groups(history: tuple[HistoryItem, ...], sources: tuple[int, ...]) -> list[range]:
    """同一输入事件和同一批调用各自成组。遇到不完整的批次时不重排历史。"""
    groups = []
    i = 0
    while i < len(sources):
        start = i
        item = history[i]
        i += 1
        if isinstance(item, UserMessage):
            while i < len(sources) and sources[i] == sources[start]:
                i += 1
        elif isinstance(item, AssistantMessage):
            calls = [block.id for block in item.content if isinstance(block, ToolCallBlock)]
            results = []
            while i < len(sources) and isinstance(result := history[i], tuple):
                results.append(result[0])
                i += 1
            if sorted(calls) != sorted(results):
                return []
        elif isinstance(item, tuple):
            return []
        groups.append(range(start, i))
    return groups


def _protected(history: tuple[HistoryItem, ...], groups: list[range]) -> set[int]:
    keep = set()
    users = []
    last_answer = last_call = None
    for index, group in enumerate(groups):
        item = history[group.start]
        if isinstance(item, SystemMessage):
            keep.add(index)
        elif isinstance(item, UserMessage):
            if any(isinstance(msg, UserMessage) and msg.source == "user" for msg in history[group.start:group.stop]):
                users.append(index)
        elif isinstance(item, AssistantMessage):
            if len(group) == 1 and any(isinstance(b, TextBlock) and b.text.strip() for b in item.content):
                last_answer = index
            if len(group) > 1:
                last_call = index
    if users:
        keep.update((users[0], users[-1]))
    if last_answer is not None:
        keep.add(last_answer)
    if last_call is not None:
        keep.add(last_call)
    return keep


def _excerpt(items: tuple[HistoryItem, ...], start: int, end: int) -> AssistantMessage | None:
    # 只摘录已公开的对话。工具内容、推理过程都不改写成指令。
    lines: deque[tuple[str, str]] = deque(maxlen=3)
    calls = 0
    for item in items:
        if isinstance(item, UserMessage) and item.source == "user":
            lines.append(("用户", item.text))
        elif isinstance(item, AssistantMessage):
            for block in item.content:
                if isinstance(block, TextBlock) and block.text:
                    lines.append(("助手", block.text))
                elif isinstance(block, ToolCallBlock):
                    calls += 1
    if not lines and not calls:
        return None
    parts = [f"[历史摘录，事件 {start}–{end}，仅供参考]"]
    if calls:
        parts.append(f"省略 {calls} 次工具调用及结果")
    for role, text in lines:
        snippet = text if len(text) <= 96 else text[:64] + "…" + text[-31:]
        parts.append(f"{role}「{snippet}」")
    return AssistantMessage((TextBlock("\n".join(parts)),), "local", "excerpt")


def compact_history(
    request: LlmRequest, *, sources: tuple[int, ...], input_budget: int,
    original_tokens: int, meter: TokenMeter, check_cancelled: Callable[[], None],
) -> CompactionResult:
    """sources 仅覆盖已提交的历史。候选请求末尾的本步输入始终逐条保留。"""
    best = CompactionResult(request, original_tokens)
    if original_tokens <= input_budget or not sources:
        return best
    history = request.messages
    groups = _groups(history, sources)
    if not groups:
        return best
    pinned = _protected(history, groups)
    removable = [i for i in range(len(groups)) if i not in pinned]
    clipped = list(history)
    trimmed = {}
    last_assistant = next(
        (g.start for g in reversed(groups) if isinstance(history[g.start], AssistantMessage)), 0,
    )
    # 只缩短已有后续模型回复的结果，尚未消费的批次必须保留原文。
    for i, item in enumerate(history[:last_assistant]):
        if isinstance(item, tuple) and len(item[2]) > 640:
            call_id, name, output = item
            clipped[i] = (call_id, name, output[:256] + f"\n[中段省略，事件 {sources[i]}]\n" + output[-256:])
            trimmed[i] = sources[i]

    def candidate(drop: int, *, brief: bool = False) -> CompactionResult:
        check_cancelled()
        removed = set(removable[:drop])
        messages = []
        ranges = []
        kept_results = []
        index = 0
        while index < len(groups):
            group = groups[index]
            if index not in removed:
                messages.extend(clipped[group.start:group.stop])
                kept_results.extend(trimmed[i] for i in group if i in trimmed)
                index += 1
                continue
            start = group.start
            while index in removed:
                index += 1
            stop = groups[index - 1].stop
            span = (sources[start], sources[stop - 1])
            ranges.append(span)
            summary = _excerpt(history[start:stop], *span)
            if summary:
                if brief:
                    label = f"[已省略早期历史，事件 {span[0]}–{span[1]}]"
                    summary = AssistantMessage((TextBlock(label),), "local", "excerpt")
                messages.append(summary)
        messages.extend(history[len(sources):])
        view = replace(request, messages=tuple(messages))
        tokens = count_input(meter, view)
        return CompactionResult(view, tokens, tuple(ranges), tuple(kept_results), brief)

    if trimmed:
        preview = candidate(0)
        if preview.input_tokens < best.input_tokens:
            best = preview
        if best.input_tokens <= input_budget:
            return best

    # 先验证最小保留集，再用二分查找尽量保留更多近期原文。
    if removable:
        minimum = candidate(len(removable))
        brief = minimum.input_tokens > input_budget
        if brief:
            minimum = candidate(len(removable), brief=True)
        if minimum.input_tokens < best.input_tokens:
            best = minimum
        if best.input_tokens <= input_budget:
            low, high = 1, len(removable)
            while low < high:
                mid = (low + high) // 2
                result = candidate(mid, brief=brief)
                if result.input_tokens <= input_budget:
                    best, high = result, mid
                else:
                    low = mid + 1
    return best
