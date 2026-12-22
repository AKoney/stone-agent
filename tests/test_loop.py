import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from stone_agent.core.lifecycle import PreStepDecision
from stone_agent.core.loop import AgentLoop
from stone_agent.core.runner import run_agent
from stone_agent.messages import TextBlock, ToolCallBlock, UserMessage
from stone_agent.providers import Finish, ScriptedModel, StreamChunk
from stone_agent.providers.deepseek import _api_messages
from stone_agent.tools import ToolRegistry
from stone_agent.tools.workspace import workspace_tools


def reply(block):
    return [StreamChunk(block=block), StreamChunk(finish=Finish("stop"))]


class LoopTests(unittest.TestCase):
    def test_idle_run_does_not_start_a_turn(self):
        model = ScriptedModel(script=[reply(TextBlock("回答"))])
        agent = AgentLoop(model, ToolRegistry())
        agent.run()
        self.assertEqual(agent.session.events, [])
        events = run_agent(agent, "问题")
        agent.run()
        turn_starts = [event for event in events if event.type == "turn/start"]
        self.assertEqual(turn_starts[0].data["turn"], 1)
        self.assertEqual(agent.session.events, events)

    def test_skipped_first_step_consumes_only_the_claimed_input(self):
        for decision, reason in [(PreStepDecision("reject"), "blocked"), (PreStepDecision("enter"), "completed")]:
            with self.subTest(decision=decision):
                agent = AgentLoop(ScriptedModel(), ToolRegistry())
                agent.pre_step.use(lambda payload, proceed: decision)
                agent.submit("过滤这条输入")
                pending = agent.submit("下一轮")
                agent.run()
                self.assertEqual(agent.session.events[-1].data["reason"], reason)
                agent.inbox.return_claims()
                self.assertEqual(agent.inbox.next_turn, [pending])
                self.assertEqual(agent.session.derive_messages(), [])

    def test_retry_preserves_history_without_partial_response(self):
        model = ScriptedModel(script=[
            [StreamChunk(block=TextBlock("半条回复")), StreamChunk(finish=Finish("error", "中断"))],
            reply(TextBlock("完整回复")),
        ])
        agent = AgentLoop(model, ToolRegistry())
        agent.request_error.use(lambda error, proceed: error.detail == "中断")
        with patch.object(model, "stream", wraps=model.stream) as stream:
            run_agent(agent, "问题")

        first, retry = [call.args[0].messages for call in stream.call_args_list]
        self.assertEqual(first, retry)
        history = agent.session.derive_messages()
        self.assertEqual(history[:-1], list(first))
        self.assertEqual(history[-1].content, (TextBlock("完整回复"),))
        history.clear()
        self.assertEqual(len(agent.session.derive_messages()), len(first) + 1)

    def test_failed_tool_is_visible_on_next_step_with_empty_inbox(self):
        model = ScriptedModel(script=[
            reply(ToolCallBlock("bad", "read_file", {"path": "missing.py"})),
            reply(ToolCallBlock("good", "read_file", {"path": "runner.py"})),
            reply(TextBlock("读取成功")),
        ])
        claims = []

        def record_claim(payload, proceed):
            claims.append([m.text for m in payload.messages])
            return PreStepDecision("enter", tuple(payload.messages))

        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "runner.py").write_text("example", encoding="utf-8")
            agent = AgentLoop(model, workspace_tools(root))
            agent.pre_step.use(record_claim)
            with patch.object(model, "stream", wraps=model.stream) as stream:
                events = run_agent(agent, "读取文件")

        requests = [_api_messages(call.args[0]) for call in stream.call_args_list]
        self.assertEqual(claims, [["读取文件"], [], []])
        self.assertEqual([m["role"] for m in requests[1]], ["system", "user", "assistant", "tool"])
        self.assertEqual(requests[1][-1]["tool_call_id"], "bad")
        self.assertIn("Error", requests[1][-1]["content"])
        self.assertEqual(requests[2][-1], {"role": "tool", "tool_call_id": "good", "content": "example"})
        self.assertEqual([e.data["is_error"] for e in events if e.type == "tool/result"], [True, False])
        self.assertEqual(events[-1].data["reason"], "completed")

    def test_stopping_hook_extends_current_turn(self):
        model = ScriptedModel(script=[reply(TextBlock(text)) for text in ("回答", "补充回答", "下一轮回答")])
        agent = AgentLoop(model, ToolRegistry())
        extra = UserMessage("extra", "补充说明", source="runtime-context")
        injected = False

        def inject_once(payload):
            nonlocal injected
            if payload.turn == 1 and not injected:
                injected = True
                payload.inbox.inject_next_step(extra)

        agent.turn_stopping.use(inject_once)
        first = run_agent(agent, "问题")
        second = run_agent(agent, "下一轮问题")
        steps = [(e.data["turn"], e.data["step"]) for e in first + second if e.type == "step/start"]
        self.assertEqual(steps, [(1, 1), (1, 2), (2, 1)])
        self.assertTrue(any(extra in e.input_messages for e in first))
        turn_starts = [e for e in second if e.type == "turn/start"]
        self.assertEqual(len(turn_starts), 1)
        self.assertEqual(turn_starts[0].data["turn"], 2)
        self.assertEqual(agent.session.events, first + second)

    def test_pre_step_exception_returns_unsettled_input(self):
        agent = AgentLoop(ScriptedModel(), ToolRegistry())

        def fail(payload, proceed):
            raise RuntimeError("before step/start")

        agent.pre_step.use(fail)
        question = agent.submit("读取文件")
        with self.assertRaisesRegex(RuntimeError, "before step/start"):
            agent.run()
        self.assertEqual(agent.inbox.next_turn, [question])
        non_inbox = [event.type for event in agent.session.events if event.type != "agent/inbox/spliced"]
        self.assertEqual(non_inbox, ["turn/start", "turn/end"])
