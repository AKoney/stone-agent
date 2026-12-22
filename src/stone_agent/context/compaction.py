"""历史压缩接口。原始会话日志保持不变。"""

from typing import Protocol

from stone_agent.providers.base import LlmRequest


class Compactor(Protocol):
    def compact(self, request: LlmRequest, *, input_budget: int) -> LlmRequest:
        """生成预算内的请求，保留工具调用与结果的配对关系。"""
        ...
