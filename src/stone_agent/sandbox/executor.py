"""隔离执行器的接口。接入前需要明确进程、文件和网络访问策略。"""

from typing import Protocol

from stone_agent.sandbox.base import Command, CommandResult


class SandboxExecutor(Protocol):
    def execute(self, command: Command) -> CommandResult:
        """在受限环境中运行已授权的命令。"""
        ...
