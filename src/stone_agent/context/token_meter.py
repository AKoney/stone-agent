"""模型相关的用量估算接口。当前循环未启用预算限制。"""

from typing import Protocol

from stone_agent.providers.base import LlmRequest


class TokenMeter(Protocol):
    def count_input(self, request: LlmRequest) -> int:
        """估算整个请求的输入 token 数，包括指令、工具和历史。"""
        ...
