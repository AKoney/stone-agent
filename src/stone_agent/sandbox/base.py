"""隔离执行所需的输入和结果。"""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Command:
    argv: tuple[str, ...]
    workspace: Path
    timeout_seconds: float


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str
    stderr: str
