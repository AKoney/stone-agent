"""兼容旧导入。新代码请使用 stone_agent.extensions.hooks。"""

from stone_agent.extensions.hooks import Next, Serial, SerialListener, Waterfall, WaterfallListener

__all__ = [
    "Next",
    "Serial",
    "SerialListener",
    "Waterfall",
    "WaterfallListener",
]
