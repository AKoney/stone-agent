import io
import ssl
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import Mock, call, patch
from urllib.error import HTTPError, URLError

from stone_agent.core import AgentLoop, run_agent
from stone_agent.core.cancellation import Cancellation, CancelToken
from stone_agent.interfaces.interaction import transcript
from stone_agent.messages import TextBlock, ToolCallBlock
from stone_agent.policies.retry import RetryPolicy
from stone_agent.providers import Finish, ScriptedModel, StreamChunk
from stone_agent.providers.deepseek import DeepSeekModel, _retry_after
from stone_agent.session import SessionLog
from stone_agent.session.storage import JsonlSessionStore
from stone_agent.tools import ToolOutcome, ToolRegistry, ToolSpec


def reply(*blocks):
    return [StreamChunk(block=block) for block in blocks] + [StreamChunk(finish=Finish("stop"))]


def failure(kind="timeout", **kwargs):
    return [StreamChunk(finish=Finish("error", "failed", error_kind=kind, **kwargs))]


def events(agent, kind):
    return [event.data for event in agent.session.events if event.type == kind]


class RetryTests(unittest.TestCase):
    def test_backoff_is_capped_and_reuses_history_without_partial_output(self):
        partial = [StreamChunk(block=TextBlock("partial")), *failure()]
        model = ScriptedModel(script=[partial, failure("server"), failure("rate_limit"), reply(TextBlock("ok"))])
        agent = AgentLoop(model, ToolRegistry(), retry_policy=RetryPolicy(initial_delay=1, max_delay=3))
        with patch.object(CancelToken, "wait") as wait, patch.object(model, "stream", wraps=model.stream) as stream:
            run_agent(agent, "A")
        self.assertEqual(wait.call_args_list, [call(1), call(2), call(3)])
        requests = [invocation.args[0] for invocation in stream.call_args_list]
        self.assertEqual(requests, [requests[0]] * 4)
        self.assertEqual(len(events(agent, "step/input-committed")), 1)
        self.assertEqual([d["error_kind"] for d in events(agent, "assistant/attempt")],
                         ["timeout", "server", "rate_limit"])
        self.assertEqual([d["next_attempt"] for d in events(agent, "assistant/retry")], [2, 3, 4])
        restored = SessionLog.from_jsonl(agent.session.to_jsonl())
        self.assertEqual(restored.events, agent.session.events)
        self.assertEqual([m["text"] for m in transcript(restored.events)], ["A", "ok"])

    def test_permanent_errors_and_exhausted_budget_cannot_be_overridden(self):
        for status in (400, 401, 402, 403, 404, 422, 501, 505):
            with self.subTest(status=status):
                model = ScriptedModel(script=[failure("unknown", status_code=status)])
                agent = AgentLoop(model, ToolRegistry())
                override = Mock(return_value=True)
                agent.request_error.use(override)
                with self.assertRaisesRegex(RuntimeError, "failed"):
                    run_agent(agent, "A")
                override.assert_not_called()
                self.assertEqual(events(agent, "assistant/retry"), [])
                self.assertNotEqual(events(agent, "assistant/attempt")[0]["error_kind"], "unknown")
        agent = AgentLoop(ScriptedModel(script=[failure()]), ToolRegistry(), max_retries=0)
        with self.assertRaisesRegex(RuntimeError, "failed"):
            run_agent(agent, "A")
        self.assertEqual(events(agent, "assistant/retry"), [])

    def test_budgets_reset_per_step_and_retries_never_dispatch_partial_tool_calls(self):
        partial = StreamChunk(block=ToolCallBlock("discarded", "read", {}))
        model = ScriptedModel(script=[
            [partial, *failure()], batch(1, {}), failure("connection"), reply(TextBlock("ok")),
        ])
        body = Mock(return_value=ToolOutcome("done"))
        agent = AgentLoop(model, registry(body), max_retries=1, retry_policy=RetryPolicy(initial_delay=0))
        run_agent(agent, "A")
        body.assert_called_once()
        self.assertEqual([item["call_id"] for item in events(agent, "tool/result")], ["1-0"])
        self.assertEqual([item["attempt"] for item in events(agent, "assistant/attempt")], [1, 1])
        self.assertNotIn("discarded", agent.session.to_jsonl())
        self.assertEqual(events(agent, "turn/end")[-1]["reason"], "completed")

    def test_timeout_from_provider_is_bounded_and_does_not_log_exception_body(self):
        model = ScriptedModel()
        agent = AgentLoop(model, ToolRegistry(), max_retries=1, retry_policy=RetryPolicy(initial_delay=0))
        with patch.object(model, "stream", side_effect=TimeoutError("sensitive body")) as send:
            with self.assertRaisesRegex(RuntimeError, "超时"):
                run_agent(agent, "A")
        self.assertEqual(send.call_count, 2)
        self.assertEqual([item["error_kind"] for item in events(agent, "assistant/attempt")], ["timeout"] * 2)
        self.assertNotIn("sensitive body", agent.session.to_jsonl())

    def test_transient_status_codes_and_retry_after(self):
        policy = RetryPolicy()
        for status in (408, 429, 500, 502, 503, 504):
            finish = Finish("error", status_code=status, retry_after=5)
            self.assertEqual(policy.next_delay(finish, 1, 3, bool), 5)
        self.assertIsNone(policy.next_delay(Finish("error", status_code=429, retry_after=31), 1, 3, bool))
        self.assertIsNone(policy.next_delay(Finish("error"), 1, 3, bool))
        self.assertIsNone(_retry_after("not a date"))
        date = datetime(2030, 1, 1, tzinfo=timezone.utc)
        with patch("stone_agent.providers.deepseek.datetime") as clock:
            clock.now.return_value = date
            self.assertEqual(_retry_after(format_datetime(date.replace(second=12), usegmt=True)), 12)

    def test_hook_can_veto_transient_errors(self):
        agent = AgentLoop(ScriptedModel(script=[failure()]), ToolRegistry())
        agent.request_error.use(lambda *_: False)
        with self.assertRaisesRegex(RuntimeError, "failed"):
            run_agent(agent, "A")
        self.assertEqual(events(agent, "assistant/retry"), [])

    def test_cancel_interrupts_wait_and_prevents_next_request(self):
        waiting = Event()
        original = CancelToken.wait

        def signal_wait(token, seconds):
            waiting.set()
            original(token, seconds)

        model = ScriptedModel(script=[failure(), reply(TextBlock("unexpected"))])
        agent = AgentLoop(model, ToolRegistry(), retry_policy=RetryPolicy(initial_delay=3))
        agent.submit("A")
        next_message = agent.submit("B")
        with patch.object(CancelToken, "wait", signal_wait), ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(agent.run)
            self.assertTrue(waiting.wait(timeout=2))
            self.assertTrue(agent.cancel("stop", keep_inbox=True))
            with self.assertRaisesRegex(Cancellation, "stop"):
                future.result(timeout=1)
        self.assertEqual(model._cursor, 1)
        self.assertEqual(agent.inbox.next_turn, [next_message])
        self.assertEqual(events(agent, "turn/end")[-1]["reason"], "aborted")

    def test_deepseek_http_and_stream_failures_use_policy_without_network(self):
        model = DeepSeekModel("dummy", "offline")
        agent = AgentLoop(model, ToolRegistry())
        limit = HTTPError("https://example.invalid", 429, "slow down", {"Retry-After": "4"}, io.BytesIO())
        interrupted = io.BytesIO(b'data: {"choices":[{"delta":{"content":"partial"}}]}\n')
        ok = io.BytesIO(b'data: {"choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}]}\ndata: [DONE]\n')
        with patch.object(model._http, "open", side_effect=[limit, interrupted, ok]), patch.object(CancelToken, "wait") as wait:
            run_agent(agent, "A")
        self.assertEqual(wait.call_args_list, [call(4), call(1)])
        self.assertEqual([d["error_kind"] for d in events(agent, "assistant/attempt")], ["rate_limit", "connection"])
        self.assertEqual(transcript(agent.session.events)[-1]["text"], "ok")
        self.assertNotIn("dummy", agent.session.to_jsonl())

    def test_deepseek_invalid_payload_and_certificate_are_not_retried(self):
        model = DeepSeekModel("dummy", "offline")
        for response, kind in [
            (io.BytesIO(b"data: invalid\n"), "invalid_response"),
            (URLError(ssl.SSLCertVerificationError()), "configuration"),
        ]:
            with self.subTest(kind=kind), patch.object(model._http, "open", side_effect=[response]) as send:
                agent = AgentLoop(model, ToolRegistry())
                agent.request_error.use(lambda *_: True)
                with self.assertRaises(RuntimeError):
                    run_agent(agent, "A")
                self.assertEqual(events(agent, "assistant/attempt")[0]["error_kind"], kind)
                send.assert_called_once()

    def test_invalid_limits_rejected(self):
        for kwargs in ({"repeat_limit": 1}, {"max_retries": -1}, {"max_retries": float("inf")}):
            with self.assertRaises(ValueError):
                AgentLoop(ScriptedModel(), ToolRegistry(), **kwargs)
        for delay in (-1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                RetryPolicy(initial_delay=delay)


def batch(index, *arguments):
    return reply(*(ToolCallBlock(f"{index}-{i}", "read", args) for i, args in enumerate(arguments)))


def registry(body):
    tools = ToolRegistry()
    tools.register(ToolSpec("read", "read page", {}, body))
    return tools


class RepeatedToolTests(unittest.TestCase):
    def test_equivalent_calls_stop_with_paired_results_and_survive_replay(self):
        first = {"nested": {"a": 1, "b": 2}, "page": 1}
        second = {"page": 1, "nested": {"b": 2, "a": 1}}
        model = ScriptedModel(script=[batch(1, first), batch(2, second), batch(3, first), reply(TextBlock("next"))])
        body = Mock(return_value=ToolOutcome("same"))
        with TemporaryDirectory() as folder:
            store = JsonlSessionStore(Path(folder))
            header, log = store.create(folder, provider="scripted", model="offline")
            try:
                agent = AgentLoop(model, registry(body), session=log)
                agent.submit("A")
                pending = agent.submit("B")
                agent.run()
                self.assertEqual(body.call_count, 3)
                self.assertEqual(model._cursor, 3)
                self.assertEqual(events(agent, "turn/end")[-1]["reason"], "blocked")
                self.assertEqual(events(agent, "guard/stop")[0]["count"], 3)
                self.assertIn("read", transcript(log.events)[-1]["text"])
                self.assertEqual([e["call_id"] for e in events(agent, "tool/result")], ["1-0", "2-0", "3-0"])
            finally:
                log.close()
            _, restored = store.open(header.session_id)
            try:
                self.assertEqual(restored.events, log.events)
                self.assertEqual(restored.derive_messages(), log.derive_messages())
                resumed = AgentLoop.from_session(model, registry(body), restored)
                self.assertEqual(resumed.inbox.next_turn, [pending])
                resumed.run()
                self.assertEqual(events(resumed, "turn/end")[-1]["reason"], "completed")
            finally:
                restored.close()

    def test_pagination_changing_results_and_partial_batch_matches_progress(self):
        pages = [batch(i, {}, {"page": i}) for i in range(4)]
        changes = [batch(i, {}) for i in range(4)]
        body = Mock(side_effect=[ToolOutcome("same")] * 8 + [
            ToolOutcome("1"), ToolOutcome("2"), ToolOutcome("2", is_error=True), ToolOutcome("3"),
        ])
        model = ScriptedModel(script=[*pages, *changes, reply(TextBlock("ok"))])
        agent = AgentLoop(model, registry(body), repeat_limit=2)
        run_agent(agent, "A")
        self.assertEqual(body.call_count, 12)
        self.assertEqual(events(agent, "guard/stop"), [])
        self.assertEqual(events(agent, "turn/end")[-1]["reason"], "completed")

    def test_uses_executed_arguments_and_resets_between_turns(self):
        model = ScriptedModel(script=[batch(i, {"page": i}) for i in range(3)] + [reply(TextBlock("ok"))])
        tools = registry(lambda args: ToolOutcome("same"))

        def normalize(payload, proceed):
            payload.arguments["page"] = 1
            return proceed()

        tools.pre_execute.use(normalize)
        agent = AgentLoop(model, tools, repeat_limit=2)
        run_agent(agent, "A")
        self.assertEqual(events(agent, "turn/end")[-1]["reason"], "blocked")
        run_agent(agent, "B")
        self.assertEqual(events(agent, "turn/end")[-1]["reason"], "completed")

    def test_guard_can_be_disabled_without_disabling_step_budget(self):
        model = ScriptedModel(script=[batch(i, {}) for i in range(4)])
        agent = AgentLoop(model, ToolRegistry(), repeat_limit=None, max_steps_per_turn=4)
        run_agent(agent, "A")
        self.assertEqual(events(agent, "guard/stop"), [])
        self.assertIn("max steps", events(agent, "turn/end")[-1]["detail"])

    def test_missing_tool_can_repeat_but_new_arguments_reset_count(self):
        model = ScriptedModel(script=[batch(i, {"page": page}) for i, page in enumerate((1, 2, 2))])
        agent = AgentLoop(model, ToolRegistry(), repeat_limit=2)
        run_agent(agent, "A")
        self.assertEqual(len(events(agent, "tool/result")), 3)
        self.assertEqual(events(agent, "guard/stop")[0]["step"], 3)
