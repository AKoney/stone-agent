"""按模型可见的输入估算用量。服务端返回的用量单独记录。"""

import json
from typing import Protocol

from stone_agent.providers.base import LlmRequest
from stone_agent.providers.chat import chat_input


class TokenMeter(Protocol):
    def count_input(self, request: LlmRequest) -> int:
        """估算整个请求的输入 token 数，包括指令、工具和历史。"""
        ...


def count_input(meter: TokenMeter, request: LlmRequest) -> int:
    value = meter.count_input(request)
    if type(value) is not int or value < 0:
        raise ValueError("TokenMeter.count_input 必须返回非负整数")
    return value


class EstimatedTokenMeter:
    """通用近似值。需要模型专用分词器时可替换整个计量器。"""

    def count_input(self, request: LlmRequest) -> int:
        # 计入消息结构和工具参数，排除本地事件、鉴权和传输选项。
        data = json.dumps(chat_input(request), ensure_ascii=False, separators=(",", ":"))
        return (len(data.encode("utf-8")) + 2) // 3
