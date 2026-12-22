"""会话尾修复：在中断或崩溃恢复时补齐未闭合的工具结果与生命周期边界。

参考 DeepSeek Harness 的 ``packages/core/session/src/repair.ts``：
- 区分尚未开始的工具调用（``TOOL_NOT_STARTED``）与已记录开始但结果未知的工具调用
  （``TOOL_OUTCOME_UNKNOWN``）；
- 仅补齐日志尾部尚未闭合的步骤与轮次，不改动已经完成的步骤；
- 输入提交前中断时退回未确认的领取。旧版部分提交需要人工核对。
"""

from __future__ import annotations

from collections.abc import Iterable

from stone_agent.inbox import InboxProjectionState, apply_inbox_event
from stone_agent.messages import SessionEvent, SessionLog, ToolCallBlock

TOOL_NOT_STARTED = "TOOL_NOT_STARTED"
TOOL_OUTCOME_UNKNOWN = "TOOL_OUTCOME_UNKNOWN"


def open_turn_closers(events: Iterable[SessionEvent]) -> list[SessionEvent]:
    """返回需要追加到日志尾部的合成修复事件；若日志已完整闭合则返回空列表。"""
    materialized = list(events)
    if not materialized:
        return []

    open_turn: int | None = None
    open_step: int | None = None
    inbox_state = InboxProjectionState()
    requested_calls: list[ToolCallBlock] = []
    started_ids: set[str] = set()
    settled_ids: set[str] = set()

    for event in materialized:
        apply_inbox_event(inbox_state, event)
        event_type = event.type
        data = event.data
        if event_type == "turn/start":
            open_turn = data["turn"]
            open_step = None
            requested_calls.clear()
            started_ids.clear()
            settled_ids.clear()
        elif event_type == "turn/end":
            open_turn = None
            open_step = None
            requested_calls.clear()
            started_ids.clear()
            settled_ids.clear()
        elif event_type == "step/start":
            open_step = data["step"]
            requested_calls.clear()
            started_ids.clear()
            settled_ids.clear()
        elif event_type == "step/end":
            open_step = None
            requested_calls.clear()
            started_ids.clear()
            settled_ids.clear()
        elif event_type == "assistant/message" and open_step is not None:
            for block in data["message"].content:
                if isinstance(block, ToolCallBlock):
                    requested_calls.append(block)
        elif event_type == "tool/call" and open_step is not None:
            started_ids.add(data["call_id"])
        elif event_type == "tool/result" and open_step is not None:
            settled_ids.add(data["call_id"])

    if open_turn is None:
        return []

    closers: list[SessionEvent] = []
    next_seq = materialized[-1].seq + 1

    def push(event_type: str, **data: object) -> None:
        nonlocal next_seq
        closers.append(SessionEvent(seq=next_seq, type=event_type, data=dict(data)))
        next_seq += 1

    if inbox_state.legacy_partial:
        # v1 的 Hook 可能合并或改写消息，不能仅凭已落盘的 ID 猜测剩余输入。
        push(
            "agent/inbox/settled",
            claimed_ids=tuple(item.id for item in inbox_state.pending_claim),
            outcome="review",
            originals=[item.text for item in inbox_state.pending_claim],
        )
    elif inbox_state.pending_claim:
        queued = {item.id for item in (*inbox_state.next_turn, *inbox_state.next_step)}
        returning = tuple(item for item in inbox_state.pending_claim if item.id not in queued)
        if returning:
            push(
                "agent/inbox/spliced",
                target="next-turn",
                start=0,
                removed_count=0,
                inserted=returning,
                outcome="returned",
            )

    if open_step is not None:
        for block in requested_calls:
            if block.id in settled_ids:
                continue
            if block.id in started_ids:
                push(
                    "tool/result",
                    turn=open_turn,
                    step=open_step,
                    call_id=block.id,
                    name=block.name,
                    output=(
                        f"[{TOOL_OUTCOME_UNKNOWN}] 工具调用已记录开始但未记录结果，结果未知。"
                        "仅当操作为只读或幂等时重试；若可能产生副作用，请先核对外部状态。"
                    ),
                    is_error=True,
                    recovery_code=TOOL_OUTCOME_UNKNOWN,
                )
            else:
                push(
                    "tool/result",
                    turn=open_turn,
                    step=open_step,
                    call_id=block.id,
                    name=block.name,
                    output=f"[{TOOL_NOT_STARTED}] 工具调用在执行前被中断，如仍需要可重新调用。",
                    is_error=True,
                    recovery_code=TOOL_NOT_STARTED,
                )
        push("step/end", turn=open_turn, step=open_step)

    push("turn/end", turn=open_turn, reason="interrupted", detail="session interrupted")
    return closers


def repair_session_log(session: SessionLog) -> list[SessionEvent]:
    """检测并向 ``session`` 追加中断修复事件，返回本次追加的事件列表。"""
    closers = open_turn_closers(session.events)
    appended: list[SessionEvent] = []
    for event in closers:
        appended.append(session.append(event.type, **event.data))
    return appended
