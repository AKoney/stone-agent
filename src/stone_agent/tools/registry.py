"""管理工具定义和模型可见的 schema，调用交给执行器。"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from stone_agent.session.log import SessionLog
from stone_agent.tools.base import ToolBatchResult, ToolCall, ToolSpec
from stone_agent.tools.executor import ToolExecutor


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}
        self.executor = ToolExecutor(self._tools.get)
        self.pre_execute = self.executor.pre_execute
        self.post_execute = self.executor.post_execute

    def register(self, spec: ToolSpec) -> None:
        self._tools[spec.name] = spec

    def schemas(self) -> list[dict[str, Any]]:
        return [
            {"name": spec.name, "description": spec.description, "parameters": spec.parameters}
            for spec in self._tools.values()
        ]

    def execute(
        self,
        calls: list[ToolCall],
        log: SessionLog,
        turn: int,
        step: int,
        *,
        should_abort: Callable[[], bool] | None = None,
    ) -> ToolBatchResult:
        return self.executor.execute(calls, log, turn, step, should_abort=should_abort)
