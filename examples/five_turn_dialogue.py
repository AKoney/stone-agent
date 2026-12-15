"""用 DeepSeek 和真实工作区工具生成五轮对话的 JSON 轨迹。"""

import argparse
import json
import os
import sys
import warnings
from collections.abc import Iterator
from dataclasses import asdict
from getpass import GetPassWarning, getpass
from pathlib import Path

from stone_agent.config import load_deepseek_config
from stone_agent.deepseek import DeepSeekModel, _api_messages
from stone_agent.interaction import transcript
from stone_agent.loop import AgentLoop, PreStepDecision, PreStepPayload, TurnStoppingPayload
from stone_agent.messages import SessionEvent, UserMessage
from stone_agent.model import LlmRequest, StreamChunk
from stone_agent.runner import run_agent
from stone_agent.workspace import workspace_tools

ROOT = Path(__file__).resolve().parents[1]
# 只向工具开放包目录。根目录中可能包含 API Key 和本地对话记录。
WORKSPACE = ROOT / "src" / "stone_agent"
DEFAULT_CONFIG = ROOT / "deepseek.config.json"

PROMPTS = (
    "用 list_files 查看当前目录，再用 read_file 读 __main__.py。用两句话告诉我命令行从哪里开始。",
    "对 runner.py 调用 file_info 和 read_file。说清 submit、run 的顺序以及函数的返回值。",
    "先用 search_text 在 loop.py 找到 step/start，再用 read_lines 读取定位到的附近几行。它是在请求模型之前还是之后写入的？",
    "用 search_text 定位 inbox.py 中的 def claim，再用 read_lines 查看函数。执行完工具开始下一步时，会不会提前取走下一条用户消息？",
    "结合前面的实际结果，用四条短句总结从 submit 到模型收到工具结果的过程，这一轮无需调用工具。",
)


def hide_reasoning(message: dict) -> None:
    if message.pop("reasoning_content", None) is not None:
        message["reasoning_content_present"] = True


class RecordingModel(DeepSeekModel):
    def __init__(self, api_key: str, **options) -> None:
        super().__init__(api_key, **options)
        self.requests: list[dict] = []
        self.message_count = 0

    def stream(self, request: LlmRequest) -> Iterator[StreamChunk]:
        messages = _api_messages(request)
        new_messages = messages[self.message_count:]
        for message in new_messages:
            hide_reasoning(message)
        self.requests.append({"message_count": len(messages), "new_messages": new_messages})
        self.message_count = len(messages)
        yield from super().stream(request)


def export_event(event: SessionEvent) -> dict:
    record = asdict(event)
    if event.type == "assistant/message":
        hide_reasoning(record["data"]["message"])
    return record


def build_trace(api_key: str, options: dict) -> dict:
    tools = workspace_tools(WORKSPACE)
    model = RecordingModel(api_key, **options)
    agent = AgentLoop(
        model,
        tools,
        instructions=(
            "你是编程学习助手。按用户指定的工具读取当前工作区里的 StoneAgent 源码，"
            "依据实际工具结果用简短中文回答。优先一次发出同一步需要的全部工具调用。"
        ),
    )
    claims: list[dict] = []
    injected = False

    def record_claim(payload: PreStepPayload, _proceed) -> PreStepDecision:
        claims.append({
            "step": payload.step,
            "target": "next-turn" if payload.step == 1 else "next-step",
            "claimed": [asdict(message) for message in payload.messages],
        })
        # 这个示例只发送实际领取到的输入，避免每步追加相同的模型名。
        return PreStepDecision("enter", tuple(payload.messages))

    def add_clarification(payload: TurnStoppingPayload) -> None:
        nonlocal injected
        if payload.turn == 4 and not injected:
            injected = True
            payload.inbox.inject_next_step(UserMessage(
                id=agent.ids.next("study-context"),
                text="补充一句：即使下一步没有领到新消息，模型为何还能看到刚执行完的工具结果？不必再调用工具。",
                source="runtime-context",
            ))

    agent.pre_step.use(record_claim)
    agent.turn_stopping.use(add_clarification)
    turns = []
    for number, prompt in enumerate(PROMPTS, 1):
        print(f"正在执行第 {number}/{len(PROMPTS)} 轮", file=sys.stderr, flush=True)
        first_claim = len(claims)
        first_request = len(model.requests)
        events = run_agent(agent, prompt)
        turns.append({
            "turn": number,
            "dialogue": transcript(events),
            "claims": claims[first_claim:],
            "model_requests": model.requests[first_request:],
            "session_events": [export_event(event) for event in events],
        })
    return {
        "model": model.model,
        "workspace": WORKSPACE.name,
        "data_source": {
            "dialogue": "用户问题来自示例，助手回复来自 DeepSeek API",
            "tool_outputs": "工具实际读取 stone_agent 工作区得到的结果",
            "new_messages": "相对上一次模型请求新增的消息",
        },
        "available_tools": [schema["name"] for schema in tools.schemas()],
        "turns": turns,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--output", type=Path, help="写入指定 JSON 文件，省略时输出到终端")
    args = parser.parse_args()

    try:
        options = load_deepseek_config(args.config)
        configured_key = options.pop("api_key")
        api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip() or configured_key
        if not api_key and sys.stdin.isatty():
            with warnings.catch_warnings():
                warnings.simplefilter("error", GetPassWarning)
                api_key = getpass("DeepSeek API Key（输入时不显示）: ").strip()
        if not api_key:
            parser.error("请配置 API Key、设置 DEEPSEEK_API_KEY，或在终端输入")
        trace = json.dumps(build_trace(api_key, options), ensure_ascii=False, indent=2) + "\n"
        if args.output is None:
            sys.stdout.write(trace)
        else:
            args.output.write_text(trace, encoding="utf-8")
    except (OSError, ValueError, RuntimeError, EOFError, GetPassWarning) as error:
        print(f"无法完成五轮对话：{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
