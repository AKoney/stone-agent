"""限制单轮步数并确保同一批工具调用可以按 ID 唯一配对。"""

from collections.abc import Sequence

from stone_agent.messages import ToolCallBlock

DEFAULT_MAX_STEPS_PER_TURN = 20


def validate_limits(max_steps_per_turn: int, max_retries: int) -> None:
    if max_steps_per_turn < 1:
        raise ValueError("max_steps_per_turn must be >= 1")
    if max_retries < 0:
        raise ValueError("max_retries must be >= 0")


def validate_tool_calls(calls: Sequence[ToolCallBlock]) -> None:
    if len({call.id for call in calls}) != len(calls):
        raise RuntimeError("同一步骤中出现重复的工具调用 ID")
