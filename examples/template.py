"""在同一会话中依次提交任意数量的问题，每轮输出一行 JSON。"""

import argparse
import json
import os
from collections.abc import Iterable, Iterator
from pathlib import Path

from stone_agent import AgentLoop
from stone_agent.config import load_deepseek_config
from stone_agent.core.runner import run_agent
from stone_agent.interfaces.interaction import create_agent, transcript
from stone_agent.session import SessionEvent


def summarize_turn(events: list[SessionEvent]) -> dict:
    end = events[-1].data
    return {
        "turn": end["turn"],
        "dialogue": transcript(events),
        "tools": [
            {
                "step": event.data["step"],
                "name": event.data["name"],
                "call_id": event.data["call_id"],
                "is_error": event.data["is_error"],
            }
            for event in events if event.type == "tool/result"
        ],
        "reason": end["reason"],
    }


def run_dialogue(agent: AgentLoop, prompts: Iterable[str]) -> Iterator[dict]:
    """复用调用方传入的 Agent，每次只导出本轮对话和工具执行摘要。"""
    for prompt in prompts:
        if not prompt.strip():
            continue
        # 已有排队消息时，run_agent 可能一次完成多轮。
        events = run_agent(agent, prompt.strip())
        start = 0
        for index, event in enumerate(events):
            if event.type == "turn/end":
                yield summarize_turn(events[start:index + 1])
                start = index + 1


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prompts", nargs="+", help="每个参数是一轮输入")
    parser.add_argument("--workspace", type=Path, required=True, help="允许工具读取的目录")
    parser.add_argument("--config", type=Path, help="可选的 DeepSeek 配置文件")
    args = parser.parse_args()
    if any(not prompt.strip() for prompt in args.prompts):
        parser.error("问题不能为空")
    workspace = args.workspace.expanduser().resolve()
    if not workspace.is_dir():
        parser.error(f"找不到工作区目录：{workspace}")

    # 这里只负责连接示例使用的模型。也可以直接把自己的 Agent 传给 run_dialogue。
    try:
        options = load_deepseek_config(args.config) if args.config else {}
        configured_key = options.pop("api_key", "")
        api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip() or configured_key
        if not api_key:
            parser.error("请设置 DEEPSEEK_API_KEY 或用 --config 指定含 api_key 的配置文件")
        agent = create_agent(workspace, api_key, **options)
        for turn in run_dialogue(agent, args.prompts):
            print(json.dumps(turn, ensure_ascii=False), flush=True)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"对话失败：{error}\n")


if __name__ == "__main__":
    main()
