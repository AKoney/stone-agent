"""命令行与网页共用的 Agent 配置、会话恢复和消息展示。"""

from collections.abc import Iterable
from pathlib import Path

from stone_agent.context.system_prompt import WORKSPACE_INSTRUCTIONS as DEFAULT_INSTRUCTIONS
from stone_agent.core.loop import AgentLoop
from stone_agent.messages import TextBlock
from stone_agent.providers.deepseek import DEFAULT_BASE_URL, MODELS, DeepSeekModel
from stone_agent.session import SessionEvent, SessionLog
from stone_agent.session.storage import JsonlSessionStore, SessionHeader
from stone_agent.tools.workspace import workspace_tools


def create_agent(
    workspace: Path,
    api_key: str,
    model: str = MODELS[0],
    base_url: str = DEFAULT_BASE_URL,
    *,
    thinking: bool = False,
    reasoning_effort: str | None = None,
    stream: bool = True,
    session: SessionLog | None = None,
) -> AgentLoop:
    return AgentLoop(
        DeepSeekModel(api_key, model, base_url, thinking=thinking, reasoning_effort=reasoning_effort, stream=stream),
        workspace_tools(workspace),
        instructions=DEFAULT_INSTRUCTIONS,
        session=session,
    )


def create_persisted_agent(
    store: JsonlSessionStore,
    workspace: Path,
    api_key: str,
    model: str = MODELS[0],
    base_url: str = DEFAULT_BASE_URL,
    *,
    thinking: bool = False,
    reasoning_effort: str | None = None,
    stream: bool = True,
    session_id: str | None = None,
) -> tuple[SessionHeader, AgentLoop]:
    resolved_workspace = workspace.expanduser().resolve()
    header, session = store.create(
        resolved_workspace,
        provider="deepseek",
        model=model,
        session_id=session_id,
    )
    return _bind_agent(header, session, api_key, model, base_url, thinking, reasoning_effort, stream)


def resume_persisted_agent(
    store: JsonlSessionStore,
    session_id: str,
    api_key: str,
    *,
    model: str | None = None,
    base_url: str = DEFAULT_BASE_URL,
    thinking: bool = False,
    reasoning_effort: str | None = None,
    stream: bool = True,
) -> tuple[SessionHeader, AgentLoop]:
    header, session = store.open(session_id, repair=True)
    return _bind_agent(header, session, api_key, model, base_url, thinking, reasoning_effort, stream)


def _bind_agent(
    header: SessionHeader,
    session: SessionLog,
    api_key: str,
    model: str | None,
    base_url: str,
    thinking: bool,
    reasoning_effort: str | None,
    stream: bool,
) -> tuple[SessionHeader, AgentLoop]:
    try:
        workspace = Path(header.workspace).expanduser().resolve()
        if not workspace.is_dir():
            raise ValueError(f"原会话工作区目录不存在：{workspace}")
        agent = create_agent(
            workspace,
            api_key,
            model=model or header.model or MODELS[0],
            base_url=base_url,
            thinking=thinking,
            reasoning_effort=reasoning_effort,
            stream=stream,
            session=session,
        )
        return header, agent
    except BaseException:
        session.close()
        raise


def transcript(events: Iterable[SessionEvent]) -> list[dict[str, str]]:
    messages = []
    for event in events:
        for message in event.input_messages:
            if message.source == "user":
                messages.append({"role": "user", "text": message.text})
        if event.type == "guard/stop":
            messages.append({"role": "system", "text": event.data["detail"]})
        elif event.type == "agent/inbox/settled" and event.data["outcome"] == "review":
            originals = "\n".join(event.data["originals"])
            messages.append({"role": "system", "text": f"旧会话输入可能只写入了一部分，请核对原文后继续：\n{originals}"})
        elif event.type == "assistant/message":
            text = "".join(
                block.text for block in event.data["message"].content if isinstance(block, TextBlock)
            )
            if text:
                messages.append({"role": "assistant", "text": text})
    return messages
