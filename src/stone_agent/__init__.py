"""StoneAgent 的 Python 入口。只读会话时无需加载运行循环。"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from stone_agent.core.loop import AgentLoop

__all__ = ["AgentLoop"]


def __getattr__(name: str):
    if name == "AgentLoop":
        from stone_agent.core.loop import AgentLoop

        return AgentLoop
    raise AttributeError(name)
