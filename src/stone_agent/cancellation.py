"""兼容旧导入。新代码请使用 stone_agent.core.cancellation。"""

from stone_agent.core.cancellation import Cancellation, CancelToken

__all__ = [
    "Cancellation",
    "CancelToken",
]
