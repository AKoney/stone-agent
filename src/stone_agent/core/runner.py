"""供命令行、网页和 Python 调用方共用的 Agent 运行入口。"""

from stone_agent.core.loop import AgentLoop
from stone_agent.session.events import SessionEvent


def run_agent(agent: AgentLoop, message: str) -> list[SessionEvent]:
    """提交一条消息并驱动待处理轮次，返回本次运行新增的会话事件。"""
    start = len(agent.session.events)
    agent.submit(message)
    agent.run()
    return agent.session.events[start:]
