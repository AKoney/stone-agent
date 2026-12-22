"""核心运行时。工具单独使用取消信号时无需加载整个循环。"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from stone_agent.core.loop import AgentLoop
    from stone_agent.core.runner import run_agent

__all__ = ["AgentLoop", "run_agent"]


def __getattr__(name: str):
    if name == "AgentLoop":
        from stone_agent.core.loop import AgentLoop

        return AgentLoop
    if name == "run_agent":
        from stone_agent.core.runner import run_agent

        return run_agent
    raise AttributeError(name)
