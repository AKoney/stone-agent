"""从同一条事件推导模型历史和收件箱状态。实时追加和恢复共用这些规则。"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal

from stone_agent.messages import HistoryItem, UserMessage
from stone_agent.session.events import SessionEvent


def _parse_id_serial(value: str) -> int:
    _, sep, suffix = value.rpartition("-")
    if sep and suffix.isdigit():
        return int(suffix)
    return 0


@dataclass
class SessionProjectionState:
    """由事件流折叠出的会话状态，用于实时更新与无模型回放。"""

    history: list[HistoryItem] = field(default_factory=list)
    last_turn: int = 0
    system_committed: bool = False
    max_id_serial: int = 0


def fold_session_state(events: Iterable[SessionEvent]) -> SessionProjectionState:
    state = SessionProjectionState()
    for index, event in enumerate(events, 1):
        if event.seq != index:
            raise ValueError(f"session event seq mismatch at index {index}: got {event.seq}")
        apply_session_event(state, event)
    return state


def apply_session_event(state: SessionProjectionState, event: SessionEvent) -> None:
    event_type = event.type
    data = event.data
    if event_type == "turn/start":
        turn = data.get("turn")
        if type(turn) is int and turn > state.last_turn:
            state.last_turn = turn
    elif event_type == "system/message":
        state.history.append(data["message"])
        state.system_committed = True
    elif event_type in ("user/message", "step/input-committed"):
        for message in event.input_messages:
            state.history.append(message)
            state.max_id_serial = max(state.max_id_serial, _parse_id_serial(message.id))
    elif event_type == "assistant/message":
        state.history.append(data["message"])
    elif event_type == "tool/result":
        state.history.append((data["call_id"], data["name"], data["output"]))
    elif event_type == "agent/inbox/spliced":
        for message in data.get("inserted", ()):
            state.max_id_serial = max(state.max_id_serial, _parse_id_serial(message.id))


InboxTarget = Literal["next-turn", "next-step"]


@dataclass
class InboxProjectionState:
    next_turn: list[UserMessage] = field(default_factory=list)
    next_step: list[UserMessage] = field(default_factory=list)
    pending_claim: list[UserMessage] = field(default_factory=list)
    legacy_partial: bool = False


def _splice_queue(
    state: InboxProjectionState,
    *,
    target: InboxTarget,
    start: int,
    removed_count: int,
    inserted: tuple[UserMessage, ...] | list[UserMessage],
) -> list[UserMessage]:
    if target not in ("next-turn", "next-step"):
        raise ValueError(f"invalid inbox target: {target}")
    queue = state.next_turn if target == "next-turn" else state.next_step
    if start < 0 or removed_count < 0 or start + removed_count > len(queue):
        raise ValueError(f"invalid inbox splice on {target}: start={start}, removed_count={removed_count}, len={len(queue)}")
    removed = queue[start:start + removed_count]
    updated = queue[:start] + list(inserted) + queue[start + removed_count:]
    other = state.next_step if target == "next-turn" else state.next_turn
    seen: set[str] = set()
    for item in (*updated, *other):
        if item.id in seen:
            raise ValueError(f"message {item.id} is already pending")
        seen.add(item.id)
    if target == "next-turn":
        state.next_turn = updated
    else:
        state.next_step = updated
    return removed


def apply_inbox_event(state: InboxProjectionState, event: SessionEvent) -> None:
    """只替换列表，允许 SessionLog 在浅拷贝上校验事件后再发布。"""
    event_type = event.type
    data = event.data
    if event_type == "agent/inbox/spliced":
        target: InboxTarget = data["target"]
        start = int(data["start"])
        removed_count = int(data.get("removed_count", 0))
        inserted = tuple(data.get("inserted", ()))
        outcome = data.get("outcome")
        removed = _splice_queue(
            state,
            target=target,
            start=start,
            removed_count=removed_count,
            inserted=inserted,
        )
        if outcome == "returned":
            state.pending_claim = []
        elif outcome == "canceled":
            discarded = {item.id for item in removed} - {item.id for item in inserted}
            state.pending_claim = [item for item in state.pending_claim if item.id not in discarded]
        elif removed:
            state.pending_claim = state.pending_claim + removed
    elif event_type in ("step/input-committed", "agent/inbox/settled"):
        if tuple(data["claimed_ids"]) != tuple(item.id for item in state.pending_claim):
            raise ValueError("输入确认与已领取的消息 ID 不匹配")
        state.pending_claim = []
        state.legacy_partial = False
    elif event_type == "user/message":
        # v1 逐条记录用户消息，直到有模型响应才知道整批已提交。
        state.legacy_partial = bool(state.pending_claim)
    elif event_type in ("assistant/message", "assistant/attempt", "turn/end"):
        state.pending_claim = []
        state.legacy_partial = False


def fold_inbox_state(events: Iterable[SessionEvent]) -> InboxProjectionState:
    state = InboxProjectionState()
    for event in events:
        apply_inbox_event(state, event)
    return state
