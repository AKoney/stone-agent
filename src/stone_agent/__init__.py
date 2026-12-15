"""StoneAgent · 对照 DeepSeek Harness 学习 Agent 循环。

这里只保留轮次状态机和扩展点，方便对照源码阅读。
生产实现在 deepseek-harness 的 ``packages/core/agent-loop``。
"""

from stone_agent.loop import AgentLoop

__all__ = ["AgentLoop"]
