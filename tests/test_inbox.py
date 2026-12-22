import unittest

from stone_agent.core.inbox import Inbox
from stone_agent.messages import UserMessage


class InboxTests(unittest.TestCase):
    def test_next_step_leaves_future_turn_in_queue(self):
        inbox = Inbox()
        next_question = UserMessage("user-2", "解释 runner.py")
        extra = UserMessage("context-1", "再举一个例子", source="runtime-context")
        inbox.submit(next_question)
        inbox.inject_next_step(extra)

        self.assertEqual(inbox.claim("next-step"), [extra])
        inbox.settle_claim()
        self.assertEqual(inbox.next_turn, [next_question])
        self.assertEqual(inbox.claim("next-turn"), [next_question])

    def test_return_claims_preserves_order_and_skips_requeued_ids(self):
        inbox = Inbox()
        first = UserMessage("user-1", "查看文件")
        second = UserMessage("user-2", "查看文件")
        extra = UserMessage("context-1", "输出行号", source="runtime-context")
        inbox.submit(first)
        inbox.submit(second)
        inbox.inject_next_step(extra)
        self.assertEqual(inbox.claim("next-turn"), [extra, first])
        inbox.submit(first)
        inbox.return_claims()

        self.assertEqual(inbox.next_turn, [extra, second, first])
        self.assertEqual(inbox.next_step, [])
        self.assertEqual(inbox._pending_claim, [])

    def test_settle_does_not_clear_claimed_messages(self):
        inbox = Inbox()
        question = UserMessage("user-1", "解释 claim")
        inbox.submit(question)
        claimed = inbox.claim("next-turn")
        inbox.settle_claim()
        inbox.return_claims()
        self.assertEqual(claimed, [question])
        self.assertFalse(inbox.has_pending)
