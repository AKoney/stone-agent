"""兼容旧导入。新代码请使用 stone_agent.providers.deepseek。"""

from stone_agent.providers.deepseek import (
    DeepSeekModel,
    MODELS,
    DEFAULT_BASE_URL,
    _api_messages,
    _response_chunks,
    _completion_chunks,
    _finish_chunks,
)

__all__ = [
    "DeepSeekModel",
    "MODELS",
    "DEFAULT_BASE_URL",
]
