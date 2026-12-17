"""收件箱：下一轮的用户消息，以及下一步才能看见的注入。

领取规则与 Harness 一致：

- ``next-turn`` 每次只取队列头部的一条，交给新轮次。
- ``next-step`` 在步骤边界整批取走，不顺带消费下一条用户消息。
- 轮次在 ``step/start`` 之前失败时，把尚未开步的领取退回 ``next-turn``。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from stone_agent.messages import UserMessage

InboxTarget = Literal["next-turn", "next-step"]


@dataclass
class Inbox:
    next_turn: list[UserMessage] = field(default_factory=list)
    next_step: list[UserMessage] = field(default_factory=list)
    _pending_claim: list[UserMessage] = field(default_factory=list)

    def submit(self, message: UserMessage) -> None:
        self._insert("next-turn", message)

    def inject_next_step(self, message: UserMessage) -> None:
        self._insert("next-step", message)

    @property
    def has_pending(self) -> bool:
        return bool(self.next_turn or self.next_step)

    def claim(self, target: InboxTarget) -> list[UserMessage]:
        claimed = self.next_step[:]
        self.next_step.clear()
        if target == "next-turn" and self.next_turn:
            claimed.append(self.next_turn.pop(0))
        self._pending_claim = claimed[:]
        return claimed

    def settle_claim(self) -> None:
        """开步或 Hook 明确处理完输入后，这次领取不再退回。"""
        self._pending_claim.clear()

    def return_claims(self) -> None:
        """``turn/end`` 之前调用。已排队的消息不重复插入。"""
        queued = {message.id for message in (*self.next_turn, *self.next_step)}
        returning = [message for message in self._pending_claim if message.id not in queued]
        self.next_turn = returning + self.next_turn
        self._pending_claim.clear()

    def _insert(self, target: InboxTarget, message: UserMessage) -> None:
        queued = {item.id for item in (*self.next_turn, *self.next_step)}
        if message.id in queued:
            raise ValueError(f"message {message.id} is already pending")
        if target == "next-turn":
            self.next_turn.append(message)
        else:
            self.next_step.append(message)
