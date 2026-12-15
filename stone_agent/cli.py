"""交互式命令行入口。"""

from __future__ import annotations

import argparse
import os
import sys
import warnings
from getpass import GetPassWarning, getpass
from pathlib import Path

from stone_agent.config import load_deepseek_config
from stone_agent.deepseek import MODELS
from stone_agent.interaction import create_agent, transcript
from stone_agent.runner import run_agent


def main() -> int:
    parser = argparse.ArgumentParser(description="在选定的工作区运行 StoneAgent（DeepSeek）")
    parser.add_argument("--workspace", type=Path, help="工作区目录，省略时在终端询问")
    parser.add_argument("--config", type=Path, help="从 JSON 文件读取 DeepSeek 请求选项")
    parser.add_argument("--model", choices=MODELS, help="覆盖配置中的模型，默认使用 deepseek-flash")
    parser.add_argument("--base-url", help="覆盖 OpenAI 兼容 API 基址")
    args = parser.parse_args()
    interactive = sys.stdin.isatty()

    try:
        workspace = args.workspace
        if workspace is None:
            entered = input("工作区路径 [当前目录]: ").strip() if interactive else ""
            workspace = Path(entered or ".")
        workspace = workspace.expanduser().resolve()
        if not workspace.is_dir():
            parser.error(f"工作区目录不存在：{workspace}")

        options = load_deepseek_config(args.config) if args.config is not None else {}
        if args.model is not None:
            options["model"] = args.model
        if args.base_url is not None:
            options["base_url"] = args.base_url
        configured_key = options.pop("api_key", "")
        api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip() or configured_key
        if not api_key and interactive:
            with warnings.catch_warnings():
                warnings.simplefilter("error", GetPassWarning)
                api_key = getpass("DeepSeek API Key（输入时不显示）: ").strip()
        if not api_key:
            parser.error("请配置 API Key、设置 DEEPSEEK_API_KEY，或在终端输入")
        agent = create_agent(workspace, api_key, **options)
    except (ValueError, OSError, GetPassWarning) as error:
        parser.error(str(error))
    except EOFError:
        return 0
    except KeyboardInterrupt:
        print()
        return 130

    if interactive:
        print(f"工作区：{workspace}\n模型：{agent.model.model}\n输入 /exit 退出。")
    try:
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
                events = run_agent(agent, text)
            except RuntimeError as error:
                print(f"请求失败：{error}", file=sys.stderr)
                if not interactive:
                    return 1
                continue
            for message in transcript(events):
                if message["role"] == "assistant":
                    print(message["text"])
    except KeyboardInterrupt:
        if interactive:
            print()
        return 130
