"""收件箱：下一轮的用户消息，以及下一步才能看见的注入。

领取规则与 DeepSeek Harness 一致：

- ``next-turn`` 每次只取队列头部的一条，交给新轮次。
- ``next-step`` 在步骤边界整批取走，不顺带消费下一条用户消息。
- 输入提交前失败时，把尚未确认的领取退回 ``next-turn``。

队列变化、输入提交与领取结果都写入会话，实时运行与回放共用同一套状态折叠逻辑。
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from stone_agent.messages import SessionEvent, SessionLog, UserMessage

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


class Inbox:
    def __init__(self, session: SessionLog | None = None) -> None:
        if session is None:
            from stone_agent.messages import SessionLog

            session = SessionLog()
        self._session = session

    @property
    def _state(self) -> InboxProjectionState:
        return self._session.inbox_state

    @property
    def next_turn(self) -> list[UserMessage]:
        return self._state.next_turn

    @property
    def next_step(self) -> list[UserMessage]:
        return self._state.next_step

    @property
    def _pending_claim(self) -> list[UserMessage]:
        return self._state.pending_claim

    def submit(self, message: UserMessage) -> None:
        self._insert("next-turn", message)

    def inject_next_step(self, message: UserMessage) -> None:
        self._insert("next-step", message)

    @property
    def has_pending(self) -> bool:
        return bool(self._state.next_turn or self._state.next_step)

    def claim(self, target: InboxTarget) -> list[UserMessage]:
        claimed: list[UserMessage] = []
        if self._state.next_step:
            count = len(self._state.next_step)
            claimed.extend(self._state.next_step)
            self._splice("next-step", 0, count, (), outcome="claimed")
        if target == "next-turn" and self._state.next_turn:
            claimed.append(self._state.next_turn[0])
            self._splice("next-turn", 0, 1, (), outcome="claimed")
        return claimed

    @property
    def claimed_ids(self) -> tuple[str, ...]:
        return tuple(item.id for item in self._pending_claim)

    def settle_claim(self, outcome: str = "consumed") -> None:
        """记录未进入模型历史的领取结果，包括拒绝、清空和取消。"""
        if self._pending_claim:
            self._session.append("agent/inbox/settled", claimed_ids=self.claimed_ids, outcome=outcome)

    def return_claims(self) -> None:
        """``turn/end`` 之前调用。已排队的消息不重复插入。"""
        if not self._state.pending_claim:
            return
        queued = {message.id for message in (*self._state.next_turn, *self._state.next_step)}
        returning = tuple(message for message in self._state.pending_claim if message.id not in queued)
        self._splice("next-turn", 0, 0, returning, outcome="returned")

    def queued_ids(self) -> frozenset[str]:
        state = self._state
        return frozenset(item.id for item in (*state.next_step, *state.next_turn))

    def clear(self, *, discard_ids: frozenset[str] | None = None) -> None:
        """结束未决领取。取消指定消息时保留在取消请求之后到达的新输入。"""
        def discard(target: InboxTarget, queue: list[UserMessage]) -> None:
            retained = tuple(item for item in queue if discard_ids is not None and item.id not in discard_ids)
            if len(retained) != len(queue):
                self._splice(target, 0, len(queue), retained, outcome="canceled")

        discard("next-step", self._state.next_step)
        discard("next-turn", self._state.next_turn)
        self.settle_claim("canceled")

    def _insert(self, target: InboxTarget, message: UserMessage) -> None:
        queue = self._state.next_turn if target == "next-turn" else self._state.next_step
        self._splice(target, len(queue), 0, (message,), outcome=None)

    def _splice(
        self,
        target: InboxTarget,
        start: int,
        removed_count: int,
        inserted: tuple[UserMessage, ...],
        *,
        outcome: str | None,
    ) -> None:
        self._session.append(
            "agent/inbox/spliced",
            target=target,
            start=start,
            removed_count=removed_count,
            inserted=inserted,
            outcome=outcome,
        )
