"""命令行与网页共用的 Agent 配置和消息展示。"""

from collections.abc import Iterable
from pathlib import Path

from stone_agent.deepseek import DEFAULT_BASE_URL, MODELS, DeepSeekModel
from stone_agent.loop import AgentLoop
from stone_agent.messages import SessionEvent, TextBlock
from stone_agent.workspace import workspace_tools


def create_agent(
    workspace: Path,
    api_key: str,
    model: str = MODELS[0],
    base_url: str = DEFAULT_BASE_URL,
    *,
    thinking: bool = False,
    reasoning_effort: str | None = None,
    stream: bool = True,
) -> AgentLoop:
    return AgentLoop(
        DeepSeekModel(api_key, model, base_url, thinking=thinking, reasoning_effort=reasoning_effort, stream=stream),
        workspace_tools(workspace),
        instructions=(
            "你是一个编程学习助手。需要检查工作区时，使用已注册的工作区工具，"
            "工具路径以工作区为根目录。根据实际读取的内容回答。"
        ),
    )


def transcript(events: Iterable[SessionEvent]) -> list[dict[str, str]]:
    messages = []
    for event in events:
        if event.type == "user/message":
            message = event.data["message"]
            if message.source == "user":
                messages.append({"role": "user", "text": message.text})
        elif event.type == "assistant/message":
            text = "".join(
                block.text for block in event.data["message"].content if isinstance(block, TextBlock)
            )
            if text:
                messages.append({"role": "assistant", "text": text})
    return messages
