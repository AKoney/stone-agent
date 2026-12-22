"""限制单轮步数，验证工具调用 ID，识别连续无进展的步骤。"""

import json
from collections.abc import Iterable, Sequence

from stone_agent.messages import ToolCallBlock
from stone_agent.session.events import SessionEvent

DEFAULT_MAX_STEPS_PER_TURN = 20
DEFAULT_REPEAT_LIMIT = 3


def validate_limits(
    max_steps_per_turn: int, max_retries: int, repeat_limit: int | None = DEFAULT_REPEAT_LIMIT,
) -> None:
    if type(max_steps_per_turn) is not int or max_steps_per_turn < 1:
        raise ValueError("max_steps_per_turn must be >= 1")
    if type(max_retries) is not int or max_retries < 0:
        raise ValueError("max_retries must be >= 0")
    if repeat_limit is not None and (type(repeat_limit) is not int or repeat_limit < 2):
        raise ValueError("repeat_limit must be >= 2 or None")


def validate_tool_calls(calls: Sequence[ToolCallBlock]) -> None:
    if len({call.id for call in calls}) != len(calls):
        raise RuntimeError("同一步骤中出现重复的工具调用 ID")


class RepeatedToolGuard:
    """按轮次比较连续步骤的完整工具批次。只保留上一批，不持有历史日志。"""

    def __init__(self, limit: int | None = DEFAULT_REPEAT_LIMIT) -> None:
        self.limit = limit
        self._previous: tuple[tuple[str, str, bool, str], ...] = ()
        self.count = 0

    def observe(self, events: Iterable[SessionEvent]) -> str | None:
        if self.limit is None:
            return None
        arguments = {}
        batch = []
        for event in events:
            data = event.data
            if event.type == "assistant/message":
                # 未注册的工具没有 tool/call，保留模型提出的原始参数。
                for block in data["message"].content:
                    if isinstance(block, ToolCallBlock):
                        arguments[block.id] = block.arguments
            elif event.type == "tool/call":
                # pre_execute 可能改变参数，优先比较实际执行值。
                arguments[data["call_id"]] = data["arguments"]
            elif event.type == "tool/result":
                args = json.dumps(arguments[data["call_id"]], sort_keys=True, separators=(",", ":"))
                batch.append((data["name"], args, data["is_error"], data["output"]))

        current = tuple(batch)
        if not current:
            self.count = 0
        elif current == self._previous:
            self.count += 1
        else:
            self.count = 1
        self._previous = current
        if self.count < self.limit:
            return None
        names = ", ".join(dict.fromkeys(item[0] for item in current))
        return f"连续 {self.count} 步调用 {names}，参数和结果均未变化，已停止本轮。"
