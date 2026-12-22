import json
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from stone_agent.context.budget import ContextBudget, ContextBudgetExceeded
from stone_agent.context.token_meter import EstimatedTokenMeter
from stone_agent.core import AgentLoop, run_agent
from stone_agent.core.cancellation import Cancellation
from stone_agent.messages import AssistantMessage, SystemMessage, TextBlock, ToolCallBlock, UserMessage
from stone_agent.providers import Finish, LlmRequest, ScriptedModel, StreamChunk
from stone_agent.providers.deepseek import DeepSeekModel
from stone_agent.session import SessionLog
from stone_agent.tools import ToolRegistry
from stone_agent.tools.workspace import workspace_tools


def events(agent, kind):
    return [e.data for e in agent.session.events if e.type == kind]


class ContextTests(unittest.TestCase):
    def test_budget_validates_units_and_reservations(self):
        self.assertEqual(ContextBudget(100, 20, 5).input_limit, 75)
        for values in [(0, 1, 0), (5, 0, 0), (5, 2, -1), (5, 3, 2), (3, True, 0), (3.5, 1, 0)]:
            with self.subTest(values=values), self.assertRaises(ValueError):
                ContextBudget(*values)

    def test_estimate_covers_visible_inputs_without_repeating_system(self):
        def count(*messages, tools=()):
            request = LlmRequest("test", "model", "系统指令", tools, messages)
            return EstimatedTokenMeter().count_input(request)

        system = SystemMessage("系统指令")
        self.assertEqual(count(system), count())
        self.assertGreater(count(SystemMessage("长指令" * 50)), count(system))
        self.assertGreater(count(tools=({"name": "read", "description": "读取" * 50},)), count())
        self.assertEqual(count(UserMessage("x", "Hi")), count(UserMessage("id" * 100, "Hi")))
        history = [
            system, UserMessage("ctx", "当前模型", "runtime-context"),
            UserMessage("question", "read"), AssistantMessage((TextBlock("answer"),), "p", "m"),
            AssistantMessage((ToolCallBlock("1", "read", {"path": "文件"}),), "p", "m", "reason"),
            ("1", "read", "文件内容" * 100),
        ]
        counts = [count(*history[:i]) for i in range(1, len(history) + 1)]
        self.assertTrue(all(b > a for a, b in zip(counts, counts[1:])))

    def test_overflow_preserves_claim_then_replay_accepts_exact_fit(self):
        model = ScriptedModel(script=[[StreamChunk(block=TextBlock("ok"))]])
        meter = Mock()
        meter.count_input.return_value = 76
        agent = AgentLoop(model, ToolRegistry(), context_budget=ContextBudget(100, 20, 5), token_meter=meter)
        question = agent.submit("你好")
        with patch.object(model, "stream") as stream, self.assertRaisesRegex(ContextBudgetExceeded, "76.*75"):
            agent.run()
        stream.assert_not_called()
        self.assertEqual(agent.inbox.next_turn, [question])
        self.assertFalse(agent.session.derive_messages())
        self.assertFalse(events(agent, "assistant/retry"))
        self.assertTrue(events(agent, "context/estimate")[0]["exceeded"])
        log = SessionLog.from_jsonl(agent.session.to_jsonl())
        resumed = AgentLoop.from_session(
            model, ToolRegistry(), log, context_budget=ContextBudget(101, 20, 5), token_meter=meter,
        )
        resumed.run()
        self.assertEqual(log.derive_messages().count(question), 1)
        self.assertFalse(resumed.inbox.has_pending)
        self.assertEqual(events(resumed, "context/estimate")[-1]["input_limit"], 76)

    def test_cancel_during_estimate_does_not_commit_inputs(self):
        model = ScriptedModel()
        agent = AgentLoop(model, ToolRegistry())
        question = agent.submit("pending")
        agent.session.subscribe(lambda event: event.type == "context/estimate" and agent.cancel(keep_inbox=True))
        with patch.object(model, "stream") as stream, self.assertRaises(Cancellation):
            agent.run()
        stream.assert_not_called()
        self.assertEqual(agent.inbox.next_turn, [question])
        self.assertFalse(agent.session.derive_messages())

    def test_invalid_meter_results_never_bypass_budget(self):
        for count in (-1, True, 0.5, None):
            with self.subTest(count=count):
                meter = Mock()
                meter.count_input.return_value = count
                agent = AgentLoop(ScriptedModel(), ToolRegistry(), token_meter=meter)
                with self.assertRaisesRegex(ValueError, "TokenMeter"):
                    run_agent(agent, "pending")
                self.assertTrue(agent.inbox.has_pending)

    def test_retries_reuse_one_measured_request(self):
        model = ScriptedModel(script=[
            [StreamChunk(finish=Finish("error", error_kind="timeout"))],
            [StreamChunk(finish=Finish("stop"))],
        ])
        meter = Mock(wraps=EstimatedTokenMeter())
        agent = AgentLoop(model, ToolRegistry(), token_meter=meter)
        with patch.object(model, "stream", wraps=model.stream) as stream:
            run_agent(agent, "hi")
        meter.count_input.assert_called_once()
        self.assertEqual(stream.call_count, 2)
        for call in stream.call_args_list:
            self.assertIs(call.args[0], meter.count_input.call_args.args[0])
        self.assertIsNone(events(agent, "context/estimate")[0]["input_limit"])
        self.assertFalse(events(agent, "context/usage"))

    def test_long_tool_result_blocks_followup_and_is_kept_in_history(self):
        model = ScriptedModel(script=[[StreamChunk(block=ToolCallBlock("1", "read_file", {"path": "a"}))]])
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "a").write_text("石" * 6000, encoding="utf-8")
            agent = AgentLoop(model, workspace_tools(root), context_budget=ContextBudget(3000, 100, 0))
            with patch.object(model, "stream", wraps=model.stream) as stream, self.assertRaises(ContextBudgetExceeded):
                run_agent(agent, "read")
        stream.assert_called_once()
        self.assertEqual([e["exceeded"] for e in events(agent, "context/estimate")], [False, True])
        self.assertEqual(agent.session.derive_messages()[-1], ("1", "read_file", "石" * 6000))

    def test_deepseek_usage_and_output_reservation(self):
        usage = {"prompt_tokens": 32, "completion_tokens": 7, "total_tokens": 39}
        for stream in [True, False]:
            with self.subTest(stream=stream):
                model = DeepSeekModel("dummy-key", "deepseek-flash", stream=stream)
                agent = AgentLoop(model, ToolRegistry(), context_budget=ContextBudget(1000, 123, 10))
                choice = {"finish_reason": "stop", "delta" if stream else "message": {"content": "ok"}}
                data = json.dumps({"choices": [choice], "usage": usage}).encode()
                response = BytesIO(b"data: " + data + b"\n\ndata: [DONE]\n" if stream else data)
                with patch.object(model._http, "open", return_value=response) as send:
                    run_agent(agent, "hello")
                self.assertEqual(json.loads(send.call_args.args[0].data)["max_tokens"], 123)
                self.assertEqual(events(agent, "context/estimate")[0]["input_limit"], 867)
                self.assertEqual(len(events(agent, "context/usage")), 1)
                actual = events(agent, "context/usage")[0]
                self.assertEqual((actual["input_tokens"], actual["output_tokens"]), (32, 7))
                self.assertEqual(SessionLog.from_jsonl(agent.session.to_jsonl()).events, agent.session.events)
