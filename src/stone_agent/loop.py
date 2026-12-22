"""一轮一问的 agent 循环。

控制流对应 Harness 的轮次流程：

    turn/start
      claim → 组装提示词 → agent/pre-step
        reject 或首次 enter 被改空 → 关闭轮次，不调用模型
        step/start
          agent/request → prepare_call
          提交 system/message 与 step/input-committed
          从日志冻结历史并流式调用模型
          有工具调用则走工具流水线
        step/end
        工具还欠一次请求，或 next-step 有新输入 → 再开一步
      agent/turn-stopping
    turn/end
    收件箱仍有消息 → 下一轮
"""

from __future__ import annotations

from dataclasses import dataclass, field
from threading import Lock
from typing import Literal

from stone_agent.cancellation import Cancellation, CancelToken
from stone_agent.hooks import Serial, Waterfall
from stone_agent.inbox import Inbox, InboxTarget
from stone_agent.messages import (
    AssistantMessage,
    ContentBlock,
    IdFactory,
    ModelSelection,
    SessionLog,
    StepEnd,
    SystemMessage,
    TurnEnd,
    UserMessage,
)
from stone_agent.model import Finish, LanguageModel, LlmRequest, PreparedLlmCall
from stone_agent.repair import missing_tool_results
from stone_agent.tools import ToolCall, ToolRegistry

PreStepKind = Literal["enter", "reject"]


@dataclass
class PreStepPayload:
    messages: list[UserMessage]
    turn: int
    step: int
    selection: ModelSelection


@dataclass(frozen=True)
class PreStepDecision:
    kind: PreStepKind
    messages: tuple[UserMessage, ...] = ()
    reason: str = ""


@dataclass
class RequestPayload:
    turn: int
    step: int
    selection: ModelSelection


@dataclass
class TurnStoppingPayload:
    turn: int
    inbox: Inbox


@dataclass
class AssembledPrompt:
    instructions: str
    tools: tuple[dict, ...]
    runtime_context: UserMessage | None


@dataclass
class EnteredStep:
    messages: tuple[UserMessage, ...]
    prompt: AssembledPrompt
    selection: ModelSelection


@dataclass
class _Phase:
    turn: int = 0
    step: int = 0
    cancel: CancelToken = field(default_factory=CancelToken)


class AgentLoop:
    def __init__(
        self,
        model: LanguageModel,
        tools: ToolRegistry,
        *,
        instructions: str = "你是一个编程助手。需要外部信息时调用工具，拿到结果后再回答。",
        session: SessionLog | None = None,
        max_steps_per_turn: int = 20,
        max_retries: int = 3,
    ) -> None:
        if max_steps_per_turn < 1:
            raise ValueError("max_steps_per_turn must be >= 1")
        if max_retries < 0:
            raise ValueError("max_retries must be >= 0")
        self.model = model
        self.tools = tools
        self.instructions = instructions
        self.max_steps_per_turn = max_steps_per_turn
        self.max_retries = max_retries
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
        self._active_phase: _Phase | None = None

    @classmethod
    def from_session(
        cls,
        model: LanguageModel,
        tools: ToolRegistry,
        session: SessionLog,
        *,
        instructions: str = "你是一个编程助手。需要外部信息时调用工具，拿到结果后再回答。",
        max_steps_per_turn: int = 20,
        max_retries: int = 3,
    ) -> AgentLoop:
        """从已有会话日志重建 AgentLoop（无需重新调用模型或工具）。"""
        return cls(
            model,
            tools,
            instructions=instructions,
            session=session,
            max_steps_per_turn=max_steps_per_turn,
            max_retries=max_retries,
        )

    def cancel(self, reason: str = "user", *, keep_inbox: bool = False) -> bool:
        """只接受活动轮次的首次取消请求。由执行线程在安全点处理队列。"""
        with self._phase_lock:
            phase = self._active_phase
            if phase is None or phase.cancel.aborted:
                return False
            if not keep_inbox:
                phase.cancel.discard_ids = self.inbox.queued_ids()
            phase.cancel.reason = reason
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
        phase = _Phase(turn=self._next_turn)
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

    def _run_steps(self, phase: _Phase) -> tuple[TurnEnd, bool]:
        """返回本轮的结束原因，以及是否继续处理排队输入。"""
        # None 表示工具结果还需要一次模型请求。
        turn_ends: TurnEnd | None = None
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
            if turn_ends is not None and not self.inbox.next_step:
                self.turn_stopping.dispatch(TurnStoppingPayload(turn=phase.turn, inbox=self.inbox))
                phase.cancel.raise_if_aborted()
            if turn_ends is not None and not self.inbox.next_step:
                return turn_ends, True
            target = "next-step"

    def _pre_step(self, target: InboxTarget, phase: _Phase, step: int) -> EnteredStep | PreStepDecision:
        claimed = self.inbox.claim(target)
        phase.cancel.raise_if_aborted()
        selection = ModelSelection(self.model.provider, self.model.model)
        prompt = self._assemble(selection)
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

    def _assemble(self, selection: ModelSelection) -> AssembledPrompt:
        runtime = UserMessage(
            id=self.ids.next("context"),
            text=f"当前模型：{selection.provider}/{selection.model}",
            source="runtime-context",
        )
        return AssembledPrompt(
            instructions=self.instructions,
            tools=tuple(self.tools.schemas()),
            runtime_context=runtime,
        )

    def _step(self, entered: EnteredStep, phase: _Phase) -> StepEnd | None:
        if not isinstance(entered, EnteredStep):
            raise TypeError("step requires an enter decision")
        first_attempt = True
        attempts = 0
        while True:
            phase.cancel.raise_if_aborted()
            prepared = self._prepare_request(entered.selection, phase)
            # prepare 成功之后才提交模型可见输入。这里取消则两边都不写。
            phase.cancel.raise_if_aborted()
            self._admit_input(entered, phase, first_attempt)
            first_attempt = False
            request = self._freeze_request(entered, prepared)
            phase.cancel.raise_if_aborted()
            blocks, finish, reasoning_content = self._stream(prepared, request, phase)
            phase.cancel.raise_if_aborted()
            if finish.kind == "error":
                attempts += 1
                self.session.append(
                    "assistant/attempt",
                    turn=phase.turn,
                    step=phase.step,
                    detail=finish.detail,
                )
                phase.cancel.raise_if_aborted()
                retry = (
                    attempts <= self.max_retries
                    and self.request_error.dispatch(finish, lambda: False)
                )
                phase.cancel.raise_if_aborted()
                if not retry:
                    raise RuntimeError(finish.detail or "model request failed")
                continue
            tool_calls = [block for block in blocks if block.type == "tool-call"]
            if len({block.id for block in tool_calls}) != len(tool_calls):
                raise RuntimeError("同一步骤中出现重复的工具调用 ID")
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

    def _prepare_request(self, selection: ModelSelection, phase: _Phase) -> PreparedLlmCall:
        payload = RequestPayload(turn=phase.turn, step=phase.step, selection=selection)

        def fallback() -> ModelSelection:
            return selection

        chosen = self.request_hook.dispatch(payload, fallback)
        if (chosen.provider, chosen.model) != (selection.provider, selection.model):
            raise RuntimeError("agent/request 不能在步骤准备之后改提供方或模型")
        phase.cancel.raise_if_aborted()
        return self.model.prepare()

    def _admit_input(self, entered: EnteredStep, phase: _Phase, first_attempt: bool) -> None:
        if not self._system_committed:
            self.session.append(
                "system/message",
                turn=phase.turn,
                step=phase.step,
                message=SystemMessage(entered.prompt.instructions),
            )
            self._system_committed = True
        if not first_attempt:
            return
        phase.cancel.raise_if_aborted()
        self.session.append(
            "step/input-committed",
            turn=phase.turn,
            step=phase.step,
            claimed_ids=self.inbox.claimed_ids,
            messages=entered.messages,
        )

    def _freeze_request(self, entered: EnteredStep, prepared: PreparedLlmCall) -> LlmRequest:
        history = tuple(self.session.derive_messages())
        return LlmRequest(
            provider=prepared.provider,
            model=prepared.model,
            system=entered.prompt.instructions,
            tools=entered.prompt.tools,
            messages=history,
        )

    def _stream(
        self,
        prepared: PreparedLlmCall,
        request: LlmRequest,
        phase: _Phase,
    ) -> tuple[list[ContentBlock], Finish, str | None]:
        blocks: list[ContentBlock] = []
        reasoning_parts: list[str] = []
        finish = Finish("stop")
        for chunk in prepared.stream(request):
            phase.cancel.raise_if_aborted()
            if chunk.block is not None:
                blocks.append(chunk.block)
            if chunk.reasoning_content is not None:
                reasoning_parts.append(chunk.reasoning_content)
            if chunk.finish is not None:
                finish = chunk.finish
        return blocks, finish, "".join(reasoning_parts) if reasoning_parts else None
