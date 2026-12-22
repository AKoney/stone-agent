"""一轮一问的 agent 循环。

控制流对应 Harness 的轮次流程：

    turn/start
      claim → 组装提示词 → agent/pre-step
        reject 或首次 enter 被改空 → 关闭轮次，不调用模型
        step/start
          agent/request → prepare_call
          冻结候选请求并检查上下文预算
          提交 system/message 与 step/input-committed，再流式调用模型
          有工具调用则走工具流水线
        step/end
        工具还欠一次请求，或 next-step 有新输入 → 再开一步
      agent/turn-stopping
    turn/end
    收件箱仍有消息 → 下一轮
"""

from __future__ import annotations

from threading import Lock

from stone_agent.context.budget import ContextBudget, ContextBudgetExceeded
from stone_agent.context.builder import assemble_prompt, freeze_request
from stone_agent.context.compaction import compact_history
from stone_agent.context.system_prompt import DEFAULT_INSTRUCTIONS
from stone_agent.context.token_meter import EstimatedTokenMeter, TokenMeter, count_input
from stone_agent.core.cancellation import Cancellation
from stone_agent.core.inbox import Inbox, InboxTarget
from stone_agent.core.lifecycle import (
    EnteredStep,
    PreStepDecision,
    PreStepPayload,
    RequestPayload,
    TurnPhase,
    TurnStoppingPayload,
)
from stone_agent.extensions.hooks import Serial, Waterfall
from stone_agent.messages import (
    AssistantMessage,
    ContentBlock,
    IdFactory,
    ModelSelection,
    StepEnd,
    SystemMessage,
    TurnEnd,
    UserMessage,
)
from stone_agent.policies.guard import (
    DEFAULT_MAX_STEPS_PER_TURN,
    DEFAULT_REPEAT_LIMIT,
    RepeatedToolGuard,
    validate_limits,
    validate_tool_calls,
)
from stone_agent.policies.retry import DEFAULT_MAX_RETRIES, RetryPolicy, classify_failure
from stone_agent.providers.base import Finish, LanguageModel, LlmRequest, PreparedLlmCall
from stone_agent.session.log import SessionLog
from stone_agent.session.repair import missing_tool_results
from stone_agent.tools import ToolCall, ToolRegistry


class AgentLoop:
    def __init__(
        self,
        model: LanguageModel,
        tools: ToolRegistry,
        *,
        instructions: str = DEFAULT_INSTRUCTIONS,
        session: SessionLog | None = None,
        context_budget: ContextBudget | None = None,
        token_meter: TokenMeter | None = None,
        max_steps_per_turn: int = DEFAULT_MAX_STEPS_PER_TURN,
        max_retries: int = DEFAULT_MAX_RETRIES,
        retry_policy: RetryPolicy | None = None,
        repeat_limit: int | None = DEFAULT_REPEAT_LIMIT,
    ) -> None:
        validate_limits(max_steps_per_turn, max_retries, repeat_limit)
        self.model = model
        self.tools = tools
        self.instructions = instructions
        self.context_budget = context_budget
        self.token_meter = token_meter if token_meter is not None else EstimatedTokenMeter()
        self.max_steps_per_turn = max_steps_per_turn
        self.max_retries = max_retries
        self.retry_policy = retry_policy or RetryPolicy()
        self.repeat_limit = repeat_limit
        self.session = session if session is not None else SessionLog()
        self.inbox = Inbox(self.session)
        self.ids = IdFactory(self.session.max_id_serial)
        self.pre_step: Waterfall[PreStepPayload, PreStepDecision] = Waterfall()
        self.request_hook: Waterfall[RequestPayload, ModelSelection] = Waterfall()
        self.request_error: Waterfall[Finish, bool] = Waterfall()
        self.turn_stopping: Serial[TurnStoppingPayload] = Serial()
        self._system_committed = self.session.system_committed
        self._next_turn = self.session.last_turn
        self._phase_lock = Lock()
        self._active_phase: TurnPhase | None = None

    @classmethod
    def from_session(
        cls,
        model: LanguageModel,
        tools: ToolRegistry,
        session: SessionLog,
        *,
        instructions: str = DEFAULT_INSTRUCTIONS,
        context_budget: ContextBudget | None = None,
        token_meter: TokenMeter | None = None,
        max_steps_per_turn: int = DEFAULT_MAX_STEPS_PER_TURN,
        max_retries: int = DEFAULT_MAX_RETRIES,
        retry_policy: RetryPolicy | None = None,
        repeat_limit: int | None = DEFAULT_REPEAT_LIMIT,
    ) -> AgentLoop:
        """从已有会话日志重建 AgentLoop（无需重新调用模型或工具）。"""
        return cls(
            model,
            tools,
            instructions=instructions,
            session=session,
            context_budget=context_budget,
            token_meter=token_meter,
            max_steps_per_turn=max_steps_per_turn,
            max_retries=max_retries,
            retry_policy=retry_policy,
            repeat_limit=repeat_limit,
        )

    def cancel(self, reason: str = "user", *, keep_inbox: bool = False) -> bool:
        """只接受活动轮次的首次取消请求。由执行线程在安全点处理队列。"""
        with self._phase_lock:
            phase = self._active_phase
            if phase is None or phase.cancel.aborted:
                return False
            if not keep_inbox:
                phase.cancel.discard_ids = self.inbox.queued_ids()
            phase.cancel.abort(reason)
            return True

    def submit(self, text: str) -> UserMessage:
        message = UserMessage(id=self.ids.next("user"), text=text, source="user")
        self.inbox.submit(message)
        return message

    def run(self) -> None:
        """只在有输入时启动轮次。拒绝或首步被清空时暂停处理后续输入。"""
        while self.inbox.has_pending:
            if not self._turn():
                break

    def _turn(self) -> bool:
        self._next_turn += 1
        phase = TurnPhase(turn=self._next_turn)
        with self._phase_lock:
            self._active_phase = phase
        try:
            try:
                self.session.append("turn/start", turn=phase.turn)
                end, advance = self._run_steps(phase)
            finally:
                # 收尾前停止接收取消，防止最后一个检查点之后的请求被悄悄忽略。
                with self._phase_lock:
                    self._active_phase = None
            phase.cancel.raise_if_aborted()
        except (Cancellation, KeyboardInterrupt) as error:
            if not self.session.closed:
                if phase.cancel.discard_ids is None:
                    self.inbox.return_claims()
                else:
                    self.inbox.clear(discard_ids=phase.cancel.discard_ids)
                reason = error.reason if isinstance(error, Cancellation) else "keyboard-interrupt"
                self.session.append(
                    "turn/end", turn=phase.turn, reason="aborted", detail=reason,
                    keep_inbox=phase.cancel.discard_ids is None,
                )
            raise
        except BaseException as error:
            if not self.session.closed:
                self.inbox.return_claims()
                self.session.append("turn/end", turn=phase.turn, reason="error", detail=str(error))
            raise
        self.session.append("turn/end", turn=phase.turn, reason=end.kind, detail=end.detail)
        return advance

    def _run_steps(self, phase: TurnPhase) -> tuple[TurnEnd, bool]:
        """返回本轮的结束原因，以及是否继续处理排队输入。"""
        # None 表示工具结果还需要一次模型请求。
        turn_ends: TurnEnd | None = None
        guard = RepeatedToolGuard(self.repeat_limit)
        target: InboxTarget = "next-turn"
        while True:
            phase.cancel.raise_if_aborted()
            proposed_step = phase.step + 1
            if proposed_step > self.max_steps_per_turn:
                turn_ends = TurnEnd("error", f"exceeded max steps per turn ({self.max_steps_per_turn})")
                return turn_ends, False
            decision = self._pre_step(target, phase, proposed_step)
            if isinstance(decision, PreStepDecision):
                self.inbox.settle_claim("rejected")
                turn_ends = TurnEnd("blocked", decision.reason)
                return turn_ends, False
            # 工具后续步允许领取为空，因为工具结果已经在日志里。
            if not decision.messages and (phase.step == 0 or turn_ends is not None):
                self.inbox.settle_claim("empty-enter")
                if phase.step == 0:
                    turn_ends = TurnEnd("completed", "empty-enter")
                    return turn_ends, False
                return turn_ends, True
            phase.step = proposed_step
            start = self.session.append("step/start", turn=phase.turn, step=phase.step)
            try:
                step_end = self._step(decision, phase)
                if turn_ends is None or turn_ends.kind != "max-tokens":
                    if step_end is None:
                        turn_ends = None
                    elif step_end.kind == "max-tokens":
                        turn_ends = TurnEnd("max-tokens")
                    else:
                        turn_ends = TurnEnd("completed")
            except BaseException:
                # 中断时只补齐当前步骤欠下的工具结果，生命周期仍由循环关闭。
                if not self.session.closed:
                    for result in missing_tool_results(self.session.events[start.seq:]):
                        self.session.append("tool/result", turn=phase.turn, step=phase.step, **result)
                raise
            finally:
                if not self.session.closed:
                    self.session.append("step/end", turn=phase.turn, step=phase.step)
            phase.cancel.raise_if_aborted()
            # 待处理的新输入或明确结束的步骤会打断连续重复计数。
            check_batch = step_end is None and not self.inbox.next_step
            stop = guard.observe(self.session.events[start.seq:] if check_batch else ())
            if stop:
                self.session.append(
                    "guard/stop", turn=phase.turn, step=phase.step,
                    code="repeated_tools", count=guard.count, detail=stop,
                )
                return TurnEnd("blocked", stop), False
            if turn_ends is not None and not self.inbox.next_step:
                self.turn_stopping.dispatch(TurnStoppingPayload(turn=phase.turn, inbox=self.inbox))
                phase.cancel.raise_if_aborted()
            if turn_ends is not None and not self.inbox.next_step:
                return turn_ends, True
            target = "next-step"

    def _pre_step(self, target: InboxTarget, phase: TurnPhase, step: int) -> EnteredStep | PreStepDecision:
        claimed = self.inbox.claim(target)
        phase.cancel.raise_if_aborted()
        selection = ModelSelection(self.model.provider, self.model.model)
        prompt = assemble_prompt(
            self.instructions, self.tools.schemas(), selection, self.ids.next("context"),
        )
        payload = PreStepPayload(
            messages=claimed,
            turn=phase.turn,
            step=step,
            selection=selection,
        )

        def fallback() -> PreStepDecision:
            messages = list(claimed)
            if prompt.runtime_context is not None:
                messages.append(prompt.runtime_context)
            return PreStepDecision("enter", tuple(messages))

        decision = self.pre_step.dispatch(payload, fallback)
        phase.cancel.raise_if_aborted()
        if decision.kind == "reject":
            return decision
        return EnteredStep(messages=decision.messages, prompt=prompt, selection=selection)

    def _step(self, entered: EnteredStep, phase: TurnPhase) -> StepEnd | None:
        if not isinstance(entered, EnteredStep):
            raise TypeError("step requires an enter decision")
        request = None
        failures = 0
        while True:
            phase.cancel.raise_if_aborted()
            prepared = self._prepare_request(entered.selection, phase)
            phase.cancel.raise_if_aborted()
            if request is None:
                request = self._admit_input(entered, prepared, phase)
            phase.cancel.raise_if_aborted()
            try:
                blocks, finish, reasoning_content = self._stream(prepared, request, phase, failures + 1)
            except (TimeoutError, ConnectionError) as error:
                kind = "timeout" if isinstance(error, TimeoutError) else "connection"
                finish = Finish("error", "模型请求超时或连接中断", error_kind=kind)
                blocks, reasoning_content = [], None
            phase.cancel.raise_if_aborted()
            if finish.kind == "error":
                failures += 1
                self._wait_for_retry(classify_failure(finish), failures, phase)
                continue
            tool_calls = [block for block in blocks if block.type == "tool-call"]
            validate_tool_calls(tool_calls)
            message = AssistantMessage(
                content=tuple(blocks),
                provider=prepared.provider,
                model=prepared.model,
                reasoning_content=reasoning_content,
            )
            self.session.append("assistant/message", turn=phase.turn, step=phase.step, message=message)
            phase.cancel.raise_if_aborted()
            if finish.kind == "max-tokens":
                return StepEnd("max-tokens")
            if not tool_calls:
                return StepEnd("completed")
            batch = self.tools.execute(
                [ToolCall(id=block.id, name=block.name, arguments=block.arguments) for block in tool_calls],
                self.session,
                phase.turn,
                phase.step,
                should_abort=lambda: phase.cancel.aborted,
            )
            phase.cancel.raise_if_aborted()
            for context in batch.additional_contexts:
                self.inbox.inject_next_step(context)
            if batch.concluded:
                return StepEnd("completed")
            return None

    def _wait_for_retry(self, finish: Finish, failures: int, phase: TurnPhase) -> None:
        """记录失败并等待下一次尝试。拒绝重试或收到取消时直接结束。"""
        self.session.append(
            "assistant/attempt",
            turn=phase.turn,
            step=phase.step,
            detail=finish.detail,
            attempt=failures,
            error_kind=finish.error_kind,
            status_code=finish.status_code,
        )
        phase.cancel.raise_if_aborted()
        delay = self.retry_policy.next_delay(
            finish, failures, self.max_retries,
            lambda default: self.request_error.dispatch(finish, lambda: default),
        )
        phase.cancel.raise_if_aborted()
        if delay is None:
            raise RuntimeError(finish.detail or "model request failed")
        self.session.append(
            "assistant/retry", turn=phase.turn, step=phase.step,
            next_attempt=failures + 1, delay_seconds=delay,
        )
        phase.cancel.wait(delay)

    def _prepare_request(self, selection: ModelSelection, phase: TurnPhase) -> PreparedLlmCall:
        payload = RequestPayload(turn=phase.turn, step=phase.step, selection=selection)

        def fallback() -> ModelSelection:
            return selection

        chosen = self.request_hook.dispatch(payload, fallback)
        if (chosen.provider, chosen.model) != (selection.provider, selection.model):
            raise RuntimeError("agent/request 不能在步骤准备之后改提供方或模型")
        phase.cancel.raise_if_aborted()
        prepared = self.model.prepare()
        if (prepared.provider, prepared.model) != (chosen.provider, chosen.model):
            raise RuntimeError("模型适配器与已选模型不一致")
        return prepared

    def _admit_input(
        self, entered: EnteredStep, prepared: PreparedLlmCall, phase: TurnPhase,
    ) -> LlmRequest:
        # 只在候选历史中追加本步输入。超限或取消时仍可退回领取的消息。
        history = self.session.derive_messages()
        system = None
        if not self._system_committed:
            system = SystemMessage(entered.prompt.instructions)
            history.append(system)
        history.extend(entered.messages)
        budget = self.context_budget or getattr(prepared, "context_budget", None)
        request = freeze_request(
            entered.prompt, prepared, history, max_output_tokens=budget.reserved_output if budget else None,
        )
        original = estimated = count_input(self.token_meter, request)
        phase.cancel.raise_if_aborted()
        if budget and estimated > budget.input_limit:
            result = compact_history(
                request, sources=self.session.message_sources(), input_budget=budget.input_limit,
                original_tokens=original, meter=self.token_meter, check_cancelled=phase.cancel.raise_if_aborted,
            )
            phase.cancel.raise_if_aborted()
            request, estimated = result.request, result.input_tokens
            if estimated < original:
                self.session.append(
                    "context/compaction", turn=phase.turn, step=phase.step,
                    before_tokens=original, after_tokens=estimated, input_limit=budget.input_limit,
                    source_ranges=[list(span) for span in result.source_ranges],
                    trimmed_results=list(result.trimmed_results),
                    brief=result.brief,
                )
                phase.cancel.raise_if_aborted()
        exceeded = budget is not None and estimated > budget.input_limit
        self.session.append(
            "context/estimate", turn=phase.turn, step=phase.step,
            provider=request.provider, model=request.model, input_tokens=estimated, original_input_tokens=original,
            window=budget.window if budget else None, reserved_output=request.max_output_tokens,
            safety_margin=budget.safety_margin if budget else None,
            input_limit=budget.input_limit if budget else None, exceeded=exceeded,
        )
        phase.cancel.raise_if_aborted()
        if exceeded and budget is not None:
            raise ContextBudgetExceeded(estimated, budget)
        if system is not None:
            self.session.append("system/message", turn=phase.turn, step=phase.step, message=system)
            self._system_committed = True
        phase.cancel.raise_if_aborted()
        self.session.append(
            "step/input-committed",
            turn=phase.turn,
            step=phase.step,
            claimed_ids=self.inbox.claimed_ids,
            messages=entered.messages,
        )
        return request

    def _stream(
        self,
        prepared: PreparedLlmCall,
        request: LlmRequest,
        phase: TurnPhase,
        attempt: int,
    ) -> tuple[list[ContentBlock], Finish, str | None]:
        blocks: list[ContentBlock] = []
        reasoning_parts: list[str] = []
        finish = Finish("stop")
        usage = None
        for chunk in prepared.stream(request):
            phase.cancel.raise_if_aborted()
            if chunk.block is not None:
                blocks.append(chunk.block)
            if chunk.reasoning_content is not None:
                reasoning_parts.append(chunk.reasoning_content)
            if chunk.finish is not None:
                finish = chunk.finish
            if chunk.usage is not None:
                usage = chunk.usage
        if usage is not None:
            self.session.append(
                "context/usage", turn=phase.turn, step=phase.step, attempt=attempt,
                provider=request.provider, model=request.model,
                input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
            )
        return blocks, finish, "".join(reasoning_parts) if reasoning_parts else None
