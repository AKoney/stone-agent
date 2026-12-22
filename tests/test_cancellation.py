import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import Mock, patch

from stone_agent.core.cancellation import Cancellation
from stone_agent.core.loop import AgentLoop
from stone_agent.interfaces.web import WebSession
from stone_agent.messages import TextBlock, ToolCallBlock, UserMessage
from stone_agent.providers import Finish, ScriptedModel, StreamChunk
from stone_agent.session import SessionLog
from stone_agent.session.repair import TOOL_NOT_STARTED, TOOL_OUTCOME_UNKNOWN, repair_session_log
from stone_agent.session.storage import JsonlSessionStore
from stone_agent.tools import ToolOutcome, ToolRegistry, ToolSpec


def reply(*blocks):
    return [StreamChunk(block=block) for block in blocks] + [StreamChunk(finish=Finish("stop"))]


def tool_agent(body, session=None):
    tools = ToolRegistry()
    tools.register(ToolSpec("work", "test", {}, body))
    model = ScriptedModel(script=[reply(ToolCallBlock("a", "work", {}), ToolCallBlock("b", "work", {}))])
    return AgentLoop(model, tools, session=session)


class CancellationTests(unittest.TestCase):
    def assert_aborted(self, agent, reason="stop"):
        log = agent.session
        self.assertEqual(log.events[-1].type, "turn/end")
        self.assertEqual(log.events[-1].data["reason"], "aborted")
        self.assertEqual(log.events[-1].data["detail"], reason)
        replay = SessionLog.from_jsonl(log.to_jsonl())
        self.assertEqual(repair_session_log(replay), [])
        self.assertEqual(replay.derive_messages(), log.derive_messages())
        self.assertEqual(replay.inbox_state, log.inbox_state)
        self.assertFalse(agent.cancel())

    def results(self, agent):
        results = [event.data for event in agent.session.events if event.type == "tool/result"]
        self.assertEqual([r["call_id"] for r in results], ["a", "b"])
        return results

    def test_idle_cancel_never_changes_history_or_pending_queues(self):
        agent = AgentLoop(ScriptedModel(script=[reply(TextBlock("ok"))]), ToolRegistry())
        agent.submit("first")
        agent.run()
        queued = agent.submit("A")
        injected = UserMessage("extra", "X", "tool-context")
        agent.inbox.inject_next_step(injected)
        before = agent.session.to_jsonl()
        history = agent.session.derive_messages()
        for keep in (False, True):
            self.assertFalse(agent.cancel(keep_inbox=keep))
            self.assertEqual(agent.inbox.next_turn, [queued])
            self.assertEqual(agent.inbox.next_step, [injected])
            self.assertEqual(agent.session.to_jsonl(), before)
            self.assertEqual(agent.session.derive_messages(), history)

    def test_cancel_before_and_after_admission_honors_first_request(self):
        for boundary in ("turn/start", "step/start", "system/message", "step/input-committed"):
            for keep in (True, False):
                with self.subTest(boundary=boundary, keep=keep):
                    agent = AgentLoop(ScriptedModel(), ToolRegistry())
                    first, second = agent.submit("A"), agent.submit("B")

                    def cancel_at(event):
                        if event.type == boundary:
                            self.assertTrue(agent.cancel("stop", keep_inbox=keep))
                            self.assertFalse(agent.cancel("later", keep_inbox=not keep))

                    agent.session.subscribe(cancel_at)
                    with patch.object(agent.model, "stream") as stream:
                        with self.assertRaises(Cancellation):
                            agent.run()
                        stream.assert_not_called()
                    committed = boundary == "step/input-committed"
                    self.assertEqual(first in agent.session.derive_messages(), committed)
                    pending = [second] if committed else [first, second]
                    self.assertEqual(agent.inbox.next_turn, pending if keep else [])
                    self.assert_aborted(agent)

    def test_cancel_in_retry_hook_stops_before_retry(self):
        model = ScriptedModel(script=[[StreamChunk(finish=Finish("error", "retry"))]])
        agent = AgentLoop(model, ToolRegistry())
        agent.request_error.use(lambda *_: agent.cancel("stop", keep_inbox=True))
        agent.submit("A")
        second = agent.submit("B")
        with patch.object(model, "prepare", wraps=model.prepare) as prepare:
            with self.assertRaises(Cancellation):
                agent.run()
            prepare.assert_called_once()
        self.assertEqual(agent.inbox.next_turn, [second])
        self.assert_aborted(agent)

    def test_cancel_preserves_later_submissions_and_reopens_without_extra_results(self):
        for keep in (False, True):
            with self.subTest(keep=keep), TemporaryDirectory() as folder:
                store = JsonlSessionStore(Path(folder))
                header, log = store.create(folder, provider="test", model="scripted")

                def work(_):
                    agent.cancel("stop", keep_inbox=keep)
                    agent.submit("later")
                    return ToolOutcome("done")

                try:
                    agent = tool_agent(work, log)
                    agent.submit("A")
                    agent.submit("B")
                    with self.assertRaises(Cancellation):
                        agent.run()
                    self.assert_aborted(agent)
                    self.assertEqual(log.events[-1].data["keep_inbox"], keep)
                    first, second = self.results(agent)
                    self.assertEqual(first["output"], "done")
                    self.assertEqual(second["recovery_code"], TOOL_NOT_STARTED)
                finally:
                    log.close()
                for _ in range(2):
                    _, restored = store.open(header.session_id)
                    try:
                        self.assertEqual(restored.events, log.events)
                        pending = [m.text for m in restored.inbox_state.next_turn]
                        self.assertEqual(pending, ["B", "later"] if keep else ["later"])
                    finally:
                        restored.close()

    def test_duplicate_tool_ids_are_rejected_before_dispatch(self):
        body = Mock()
        agent = tool_agent(body)
        block = ToolCallBlock("repeat", "work", {})
        agent.model.script = [reply(block, block)]
        agent.submit("run")
        with self.assertRaisesRegex(RuntimeError, "重复"):
            agent.run()
        body.assert_not_called()
        self.assertFalse(any(e.type in ("assistant/message", "tool/call") for e in agent.session.events))

    def test_cancel_at_stream_end_does_not_publish_partial_text(self):
        agent = AgentLoop(ScriptedModel(), ToolRegistry())

        def stream(_request):
            yield StreamChunk(block=TextBlock("partial"))
            agent.cancel("stop")

        agent.submit("A")
        with patch.object(agent.model, "stream", stream):
            with self.assertRaises(Cancellation):
                agent.run()
        self.assertNotIn("assistant/message", [e.type for e in agent.session.events])
        self.assert_aborted(agent)

    def test_cancel_before_tool_dispatch_never_invokes_body(self):
        for boundary in ("assistant/message", "pre_execute", "tool/call"):
            with self.subTest(boundary=boundary):
                body = Mock(return_value=ToolOutcome("unexpected"))
                agent = tool_agent(body)
                if boundary == "pre_execute":
                    def cancel_before_tool(payload, proceed):
                        agent.cancel("stop")
                        return proceed()

                    agent.tools.pre_execute.use(cancel_before_tool)
                else:
                    agent.session.subscribe(lambda event: event.type == boundary and agent.cancel("stop"))
                agent.submit("A")
                with self.assertRaises(Cancellation):
                    agent.run()
                body.assert_not_called()
                self.assertEqual([r["recovery_code"] for r in self.results(agent)], [TOOL_NOT_STARTED] * 2)
                self.assert_aborted(agent)

    def test_tool_interruption_marks_unknown_and_skips_remaining_calls(self):
        for exception in (KeyboardInterrupt(), Cancellation("stop")):
            with self.subTest(exception=exception):
                body = Mock(side_effect=exception)
                agent = tool_agent(body)
                agent.submit("A")
                with self.assertRaises(type(exception)):
                    agent.run()
                body.assert_called_once()
                first, second = self.results(agent)
                self.assertEqual(first["recovery_code"], TOOL_OUTCOME_UNKNOWN)
                self.assertEqual(second["recovery_code"], TOOL_NOT_STARTED)
                self.assert_aborted(agent, "keyboard-interrupt" if isinstance(exception, KeyboardInterrupt) else "stop")

    def test_web_cancel_waits_for_active_tool_then_can_run_again(self):
        started, release = Event(), Event()

        def work(_args):
            started.set()
            release.wait(timeout=5)
            return ToolOutcome("actual result")

        web = WebSession()
        web.agent = agent = tool_agent(work)
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(web.chat, {"message": "run", "requestId": "current"})
            try:
                self.assertTrue(started.wait(timeout=3))
                pending = agent.submit("next")
                self.assertEqual(web.cancel("previous"), {"cancelled": False})
                self.assertEqual(web.cancel("current"), {"cancelled": True})
                self.assertFalse(future.done())
            finally:
                release.set()
            status = future.result(timeout=3)
            self.assertTrue(status["cancelled"])
            self.assertTrue(status["hasPending"])
        first, second = self.results(agent)
        self.assertEqual(first["output"], "actual result")
        self.assertEqual(second["recovery_code"], TOOL_NOT_STARTED)
        self.assert_aborted(agent, "user")
        self.assertEqual(agent.inbox.next_turn, [pending])
        agent.model.script.append(reply(TextBlock("ok")))
        agent.run()
        self.assertEqual(agent.session.events[-1].data["reason"], "completed")
        self.assertFalse(agent.inbox.has_pending)
