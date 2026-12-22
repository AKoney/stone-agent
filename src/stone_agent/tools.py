"""工具流水线：pre-execute → execute → post-execute → tool/result。

普通工具执行完不结束轮次，循环还欠一次模型请求，让模型看见工具结果。
某个工具把 ``concludes_turn`` 设为真时，这批结果记入日志后轮次可以关闭，不再问模型。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from stone_agent.cancellation import Cancellation
from stone_agent.hooks import Waterfall
from stone_agent.messages import SessionLog, UserMessage
from stone_agent.repair import TOOL_NOT_STARTED

ToolBody = Callable[[dict[str, Any]], "ToolOutcome"]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    run: ToolBody


@dataclass
class ToolOutcome:
    output: str
    concludes_turn: bool = False
    additional_contexts: list[UserMessage] = field(default_factory=list)
    is_error: bool = False


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class PreparedCall:
    call: ToolCall
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ToolBatchResult:
    concluded: bool
    additional_contexts: tuple[UserMessage, ...]


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}
        self.pre_execute: Waterfall[PreparedCall, PreparedCall] = Waterfall()
        self.post_execute: Waterfall[tuple[PreparedCall, ToolOutcome], ToolOutcome] = Waterfall()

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
        concluded = False
        contexts: list[UserMessage] = []

        def skip_if_cancelled(call: ToolCall) -> bool:
            if should_abort is None or not should_abort():
                return False
            log.append(
                "tool/result",
                turn=turn,
                step=step,
                call_id=call.id,
                name=call.name,
                output=f"[{TOOL_NOT_STARTED}] 执行前已取消。",
                is_error=True,
                recovery_code=TOOL_NOT_STARTED,
            )
            return True

        for call in calls:
            if skip_if_cancelled(call):
                continue
            spec = self._tools.get(call.name)
            if spec is None:
                outcome = ToolOutcome(output=f"Error: unknown tool {call.name}", is_error=True)
            else:
                prepared_call = PreparedCall(call=call, arguments=dict(call.arguments))

                def keep_prepared(current: PreparedCall = prepared_call) -> PreparedCall:
                    return current

                prepared = self.pre_execute.dispatch(prepared_call, keep_prepared)
                if skip_if_cancelled(call):
                    continue
                log.append(
                    "tool/call", turn=turn, step=step, call_id=call.id, name=call.name,
                    arguments=dict(prepared.arguments),
                )
                if skip_if_cancelled(call):
                    continue
                try:
                    outcome = spec.run(prepared.arguments)
                except Cancellation:
                    raise
                except Exception as error:
                    outcome = ToolOutcome(output=f"Error: {error}", is_error=True)

                def keep_outcome(current: ToolOutcome = outcome) -> ToolOutcome:
                    return current

                if should_abort is None or not should_abort():
                    outcome = self.post_execute.dispatch((prepared, outcome), keep_outcome)
            concluded = concluded or outcome.concludes_turn
            contexts.extend(outcome.additional_contexts)
            log.append(
                "tool/result",
                turn=turn,
                step=step,
                call_id=call.id,
                name=call.name,
                output=outcome.output,
                is_error=outcome.is_error,
            )
        return ToolBatchResult(concluded=concluded, additional_contexts=tuple(contexts))
