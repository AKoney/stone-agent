"""收件箱：下一轮的用户消息，以及下一步才能看见的注入。

领取规则与 DeepSeek Harness 一致：

- ``next-turn`` 每次只取队列头部的一条，交给新轮次。
- ``next-step`` 在步骤边界整批取走，不顺带消费下一条用户消息。
- 输入提交前失败时，把尚未确认的领取退回 ``next-turn``。

队列变化、输入提交与领取结果都写入会话，实时运行与回放共用同一套状态折叠逻辑。
"""

from __future__ import annotations

from stone_agent.messages import UserMessage
from stone_agent.session.log import SessionLog
from stone_agent.session.projection import InboxProjectionState, InboxTarget


class Inbox:
    def __init__(self, session: SessionLog | None = None) -> None:
        self._session = session if session is not None else SessionLog()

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
