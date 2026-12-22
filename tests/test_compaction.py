import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from stone_agent.context.budget import ContextBudget, ContextBudgetExceeded
from stone_agent.context.token_meter import EstimatedTokenMeter
from stone_agent.core import AgentLoop, run_agent
from stone_agent.core.cancellation import Cancellation
from stone_agent.interfaces.interaction import context_summary
from stone_agent.messages import AssistantMessage, SystemMessage, TextBlock, ToolCallBlock, UserMessage
from stone_agent.providers import Finish, ScriptedModel, StreamChunk
from stone_agent.session import SessionLog
from stone_agent.session.repair import repair_session_log
from stone_agent.session.storage import JsonlSessionStore
from stone_agent.tools import ToolRegistry


def answer(text):
    return [StreamChunk(block=TextBlock(text))]


def records(log, kind):
    return [event.data for event in log.events if event.type == kind]


def long_session(session=None):
    replies = ["开始", *[f"方案 {i} " + "细节" * 180 for i in range(24)], "决定只读，保留 JSONL"]
    agent = AgentLoop(ScriptedModel(script=[answer(text) for text in replies]), ToolRegistry(), session=session)
    run_agent(agent, "目标是做可回放的助手")
    for index in range(24):
        run_agent(agent, f"比较方案 {index}")
    run_agent(agent, "存储方式呢？")
    return agent.session


def resume(log, limit=1400, replies=None):
    model = ScriptedModel(script=replies or [answer("完成")])
    return AgentLoop.from_session(model, ToolRegistry(), log, context_budget=ContextBudget(limit + 100, 100))


def append_batch(log, output):
    calls = (ToolCallBlock("a", "read", {}), ToolCallBlock("b", "list", {}))
    log.append("assistant/message", message=AssistantMessage(calls, "scripted", "scripted-chat", "private reasoning"))
    for call in calls:
        log.append("tool/result", call_id=call.id, name=call.name, output=output)


class CompactionTests(unittest.TestCase):
    def test_long_session_retains_goal_decision_and_pending_input_without_mutating_log(self):
        log = long_session()
        original = log.derive_messages()
        before = log.to_jsonl()
        agent = resume(log)
        with patch.object(agent.model, "stream", wraps=agent.model.stream) as stream:
            events = run_agent(agent, "继续实现")
        request = stream.call_args.args[0]
        self.assertEqual(request.messages[:2], tuple(original[:2]))
        self.assertIn(original[-1], request.messages)
        self.assertEqual(request.messages[-2].text, "继续实现")
        self.assertEqual(request.messages[-1].source, "runtime-context")
        self.assertTrue(log.to_jsonl().startswith(before))
        self.assertEqual(log.derive_messages()[:len(original)], original)
        report, = records(log, "context/compaction")
        self.assertGreater(report["before_tokens"], 1400)
        self.assertLessEqual(report["after_tokens"], 1400)
        self.assertEqual(report["after_tokens"], EstimatedTokenMeter().count_input(request))
        self.assertEqual(report["after_tokens"], records(log, "context/estimate")[-1]["input_tokens"])
        self.assertIn("压缩", context_summary(events))
        start, end = report["source_ranges"][0]
        self.assertLess(start, end)
        self.assertIn(f"事件 {start}–{end}", str(request.messages))
        self.assertNotIn("历史摘录", str(log.derive_messages()))
        self.assertEqual(SessionLog.from_jsonl(log.to_jsonl()).events, log.events)

    def test_budget_change_rebuilds_from_full_history(self):
        log = long_session()
        run_agent(resume(log), "继续")
        agent = resume(SessionLog.from_jsonl(log.to_jsonl()), limit=100000)
        history = agent.session.derive_messages()
        with patch.object(agent.model, "stream", wraps=agent.model.stream) as stream:
            events = run_agent(agent, "换个角度")
        self.assertEqual(stream.call_args.args[0].messages[:-2], tuple(history))
        self.assertFalse(any(e.type == "context/compaction" for e in events))

    def test_disk_recovery_preserves_full_history_and_sources(self):
        with TemporaryDirectory() as folder:
            store = JsonlSessionStore(Path(folder))
            header, log = store.create(folder, provider="scripted", model="scripted-chat")
            try:
                long_session(log)
                run_agent(resume(log), "继续")
                before = log.derive_messages()
                sources = log.message_sources()
                self.assertEqual(len(before), len(sources))
                self.assertEqual(len(records(log, "context/compaction")), 1)
            finally:
                log.close()
            _, restored = store.open(header.session_id)
            try:
                self.assertEqual(restored.events, log.events)
                self.assertEqual(restored.derive_messages(), before)
                self.assertEqual(restored.message_sources(), sources)
                run_agent(resume(restored), "下一步")
                self.assertEqual(restored.derive_messages()[:len(before)], before)
                self.assertEqual(len(records(restored, "context/compaction")), 2)
            finally:
                restored.close()

    def test_trim_consumed_results_keep_parallel_calls_and_fresh_results(self):
        log = SessionLog()
        log.append("system/message", message=SystemMessage("系统"))
        log.append("step/input-committed", turn=1, step=1, claimed_ids=(), messages=(UserMessage("user-1", "目标"),))
        output = "开头" + "数据" * 4000 + "末尾"
        append_batch(log, output)
        # 不同步骤可以复用同一组调用 ID。
        append_batch(log, "完整的新结果")
        agent = resume(log, 1800)
        with patch.object(agent.model, "stream", wraps=agent.model.stream) as stream:
            run_agent(agent, "继续")
        items = stream.call_args.args[0].messages
        for index in (2, 5):
            self.assertEqual([b.id for b in items[index].content], ["a", "b"])
            self.assertEqual([m[0] for m in items[index + 1:index + 3]], ["a", "b"])
        self.assertTrue(items[3][2].startswith("开头"))
        self.assertTrue(items[3][2].endswith("末尾"))
        self.assertIn("事件 4", items[3][2])
        self.assertEqual(items[6][2], "完整的新结果")
        self.assertEqual(log.derive_messages()[3][2], output)
        self.assertEqual(records(log, "context/compaction")[0]["trimmed_results"], [4, 5])

    def test_cancel_after_compaction_returns_pending_input_and_replay_is_stable(self):
        log = long_session()
        agent = resume(log)
        question = agent.submit("继续")
        log.subscribe(lambda e: e.type == "context/compaction" and agent.cancel(keep_inbox=True))
        with patch.object(agent.model, "stream") as stream, self.assertRaises(Cancellation):
            agent.run()
        stream.assert_not_called()
        self.assertEqual(agent.inbox.next_turn, [question])
        cut = next(e.seq for e in log.events if e.type == "context/compaction")
        recovered = SessionLog.from_jsonl(SessionLog(log.events[:cut]).to_jsonl())
        repair_session_log(recovered)
        self.assertFalse(repair_session_log(recovered))
        replay = resume(recovered)
        replay.run()
        self.assertEqual(recovered.derive_messages().count(question), 1)
        first, second = records(recovered, "context/compaction")
        self.assertEqual(first["source_ranges"], second["source_ranges"])
        self.assertEqual(first["after_tokens"], second["after_tokens"])

    def test_retry_reuses_compacted_request_once(self):
        agent = resume(long_session(), replies=[
            [StreamChunk(finish=Finish("error", error_kind="timeout"))], answer("ok"),
        ])
        with patch.object(agent.model, "stream", wraps=agent.model.stream) as stream:
            run_agent(agent, "继续")
        self.assertEqual(len(records(agent.session, "context/compaction")), 1)
        self.assertIs(stream.call_args_list[0].args[0], stream.call_args_list[1].args[0])

    def test_whole_old_tool_batches_are_removed_without_exposing_reasoning(self):
        log = SessionLog()
        log.append("system/message", message=SystemMessage("系统"))
        log.append("step/input-committed", turn=1, step=1, claimed_ids=(), messages=(UserMessage("user-1", "目标"),))
        for i in range(20):
            append_batch(log, f"batch-{i}")
        agent = resume(log, 650)
        with patch.object(agent.model, "stream", wraps=agent.model.stream) as stream:
            run_agent(agent, "继续")
        items = stream.call_args.args[0].messages
        self.assertIn(("a", "read", "batch-19"), items)
        self.assertNotIn(("a", "read", "batch-0"), items)
        for index, item in enumerate(items):
            if isinstance(item, tuple):
                self.assertIsInstance(items[index - (1 if item[0] == "a" else 2)], AssistantMessage)
            if isinstance(item, AssistantMessage) and item.provider == "local":
                self.assertNotIn("private reasoning", item.content[0].text)
                self.assertIn("工具调用", item.content[0].text)
            if isinstance(item, AssistantMessage) and isinstance(item.content[0], ToolCallBlock):
                self.assertEqual([m[0] for m in items[index + 1:index + 3]], ["a", "b"])

    def test_unmatched_batch_prevents_compaction_and_sending(self):
        log = long_session()
        message = AssistantMessage((ToolCallBlock("pending", "read", {}),), "p", "m")
        log.append("assistant/message", message=message)
        agent = resume(log)
        with patch.object(agent.model, "stream") as stream, self.assertRaises(ContextBudgetExceeded):
            run_agent(agent, "继续")
        stream.assert_not_called()
        self.assertEqual(log.derive_messages()[-1], message)
        self.assertFalse(records(log, "context/compaction"))

    def test_custom_meter_rechecks_the_actual_candidate(self):
        class MessageMeter:
            def count_input(self, request):
                return len(request.messages)

        agent = resume(long_session(), 12)
        agent.token_meter = MessageMeter()
        with patch.object(agent.model, "stream", wraps=agent.model.stream) as stream:
            run_agent(agent, "继续")
        sent = stream.call_args.args[0]
        self.assertLessEqual(len(sent.messages), 12)
        self.assertEqual(records(agent.session, "context/compaction")[0]["after_tokens"], len(sent.messages))

    def test_irreducible_input_is_requeued_with_exact_deficit(self):
        agent = resume(long_session())
        pending = agent.submit("新问题" * 2000)
        with patch.object(agent.model, "stream") as stream, self.assertRaises(ContextBudgetExceeded) as error:
            agent.run()
        stream.assert_not_called()
        self.assertEqual(agent.inbox.next_turn, [pending])
        report, = records(agent.session, "context/compaction")
        self.assertEqual(error.exception.deficit, report["after_tokens"] - 1400)
        self.assertGreater(error.exception.deficit, 0)
        self.assertTrue(records(agent.session, "context/estimate")[-1]["exceeded"])
