"""单次模型请求的上下文容量，以 token 为单位。"""

from dataclasses import dataclass


@dataclass(frozen=True)
class ContextBudget:
    window: int
    reserved_output: int
    safety_margin: int = 0

    def __post_init__(self) -> None:
        for name in ("window", "reserved_output", "safety_margin"):
            value = getattr(self, name)
            minimum = 0 if name == "safety_margin" else 1
            if type(value) is not int or value < minimum:
                raise ValueError(f"context_budget.{name} 必须是大于等于 {minimum} 的整数")
        if self.input_limit <= 0:
            raise ValueError("上下文窗口必须大于预留输出与安全余量之和")

    @property
    def input_limit(self) -> int:
        return self.window - self.reserved_output - self.safety_margin


class ContextBudgetExceeded(RuntimeError):
    def __init__(self, estimated_input: int, budget: ContextBudget) -> None:
        self.estimated_input = estimated_input
        self.budget = budget
        self.deficit = estimated_input - budget.input_limit
        super().__init__(
            f"预计输入 {estimated_input} token，超过上下文输入预算 {budget.input_limit} token，"
            f"还需减少 {self.deficit} token。"
            "本步未发送，请检查 context_budget 或新建会话。"
        )
