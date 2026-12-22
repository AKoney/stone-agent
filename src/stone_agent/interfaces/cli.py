"""交互式命令行入口，支持创建与恢复持久化会话。"""

from __future__ import annotations

import argparse
import sys
import warnings
from getpass import GetPassWarning, getpass
from pathlib import Path

from stone_agent.config import agent_options
from stone_agent.context.budget import ContextBudgetExceeded
from stone_agent.core.cancellation import Cancellation
from stone_agent.core.runner import run_agent
from stone_agent.interfaces.interaction import (
    context_summary,
    create_persisted_agent,
    resume_persisted_agent,
    transcript,
)
from stone_agent.providers.deepseek import MODELS
from stone_agent.session.storage import JsonlSessionStore


def _resolve_api_key(api_key: str, *, interactive: bool, parser: argparse.ArgumentParser) -> str:
    if not api_key and interactive:
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            api_key = getpass("DeepSeek API Key（输入时不显示）: ").strip()
    if not api_key:
        parser.error("请配置 API Key、设置 DEEPSEEK_API_KEY，或在终端输入")
    return api_key


def main() -> int:
    parser = argparse.ArgumentParser(description="在选定的工作区运行 StoneAgent（DeepSeek）")
    parser.add_argument("--workspace", type=Path, help="工作区目录，省略时在终端询问")
    parser.add_argument("--config", type=Path, help="从 JSON 文件读取 DeepSeek 请求选项")
    parser.add_argument("--show-usage", action="store_true", help="在标准错误输出中显示最近一步的 Token 用量")
    parser.add_argument("--model", choices=MODELS, help="覆盖配置中的模型，默认使用 deepseek-flash")
    parser.add_argument("--base-url", help="覆盖 OpenAI 兼容 API 基址")
    parser.add_argument("--session-dir", type=Path, help="会话 JSONL 存储目录，默认 ~/.stone-agent/sessions")
    parser.add_argument("--resume", metavar="SESSION_ID", help="恢复指定会话继续对话")
    parser.add_argument("--list-sessions", action="store_true", help="列出可恢复的本地会话并退出")
    args = parser.parse_args()
    interactive = sys.stdin.isatty()
    store = JsonlSessionStore(args.session_dir)

    if args.list_sessions:
        for item in store.list_sessions():
            preview = f" · {item.preview}" if item.preview else ""
            print(f"{item.session_id}\t{item.created_at}\tturn={item.last_turn}\t{item.workspace}{preview}")
        return 0

    try:
        options = agent_options(args.config)
        if args.model is not None:
            options["model"] = args.model
        if args.base_url is not None:
            options["base_url"] = args.base_url
        configured_key = options.pop("api_key", "")

        if args.resume:
            api_key = _resolve_api_key(configured_key, interactive=interactive, parser=parser)
            header, agent = resume_persisted_agent(store, args.resume, api_key, **options)
            workspace = Path(header.workspace)
        else:
            workspace = args.workspace
            if workspace is None:
                entered = input("工作区路径 [当前目录]: ").strip() if interactive else ""
                workspace = Path(entered or ".")
            workspace = workspace.expanduser().resolve()
            if not workspace.is_dir():
                parser.error(f"工作区目录不存在：{workspace}")
            api_key = _resolve_api_key(configured_key, interactive=interactive, parser=parser)
            header, agent = create_persisted_agent(store, workspace, api_key, **options)
    except (ValueError, OSError, GetPassWarning) as error:
        parser.error(str(error))
    except EOFError:
        return 0
    except KeyboardInterrupt:
        print()
        return 130

    try:
        if agent.context_budget is None and getattr(agent.model, "context_budget", None) is None:
            print("模型窗口未知，仅估算输入。请在配置文件中设置 context_budget。", file=sys.stderr)
        if interactive:
            print(f"会话：{header.session_id}\n工作区：{workspace}\n模型：{agent.model.model}\n输入 /exit 退出。")
        if args.resume:
            for item in transcript(agent.session.events)[-6:]:
                if item["role"] == "system":
                    print(item["text"], file=sys.stderr)
                elif interactive:
                    prefix = "你> " if item["role"] == "user" else ""
                    print(f"{prefix}{item['text']}")
            if agent.inbox.has_pending:
                print("有未处理输入。输入 /continue 继续，或发送新消息按原顺序处理。", file=sys.stderr)
        while True:
            try:
                text = input("你> " if interactive else "").strip()
            except EOFError:
                return 0
            if text == "/exit":
                return 0
            if not text:
                continue
            try:
                if text == "/continue":
                    if not agent.inbox.has_pending:
                        print("没有待处理输入。", file=sys.stderr)
                        continue
                    before = len(agent.session.events)
                    agent.run()
                    events = agent.session.events[before:]
                else:
                    events = run_agent(agent, text)
            except Cancellation as error:
                print(f"已取消：{error.reason}", file=sys.stderr)
                if not interactive:
                    return 130
                continue
            except ContextBudgetExceeded as error:
                print(error, file=sys.stderr)
                print(f"调整配置后可用 --resume {header.session_id} 恢复会话。", file=sys.stderr)
                if agent.inbox.has_pending:
                    print("输入已保留，恢复后用 /continue 继续。", file=sys.stderr)
                return 1
            except RuntimeError as error:
                print(f"请求失败：{error}", file=sys.stderr)
                if not interactive or agent.session.closed:
                    return 1
                continue
            if args.show_usage and (summary := context_summary(events)):
                print(summary, file=sys.stderr)
            for message in transcript(events):
                if message["role"] == "assistant":
                    print(message["text"])
                elif message["role"] == "system":
                    print(message["text"], file=sys.stderr)
    except OSError as error:
        print(f"会话读写失败，请重新打开：{error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        if interactive:
            print()
        return 130
    finally:
        agent.session.close()


if __name__ == "__main__":
    raise SystemExit(main())
