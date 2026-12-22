"""兼容原有 stone-agent 命令入口。"""

from stone_agent.interfaces.cli import main

__all__ = ["main"]

if __name__ == "__main__":
    raise SystemExit(main())
