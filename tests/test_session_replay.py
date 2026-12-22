import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from stone_agent.core.cancellation import Cancellation
from stone_agent.core.lifecycle import PreStepDecision
from stone_agent.core.loop import AgentLoop
from stone_agent.core.runner import run_agent
from stone_agent.interfaces.interaction import create_persisted_agent, resume_persisted_agent, transcript
from stone_agent.interfaces.web import WebSession
from stone_agent.messages import (
    AssistantMessage,
    TextBlock,
    ToolCallBlock,
    UserMessage,
)
from stone_agent.providers import Finish, ScriptedModel, StreamChunk
from stone_agent.providers.deepseek import _api_messages
from stone_agent.session import SessionLog
from stone_agent.session.repair import TOOL_NOT_STARTED, TOOL_OUTCOME_UNKNOWN, open_turn_closers, repair_session_log
from stone_agent.session.storage import JsonlSessionStore
from stone_agent.tools import ToolOutcome, ToolRegistry, ToolSpec
from stone_agent.tools.workspace import workspace_tools


def reply(block):
    return [StreamChunk(block=block), StreamChunk(finish=Finish("stop"))]


class SessionReplayTests(unittest.TestCase):
    def test_crash_at_each_input_boundary_preserves_order(self):
        agent = AgentLoop(ScriptedModel(script=[reply(TextBlock("ok")), reply(TextBlock("done"))]), ToolRegistry())
        first = agent.submit("A")
        second = agent.submit("B")
        agent.run()
        for event in agent.session.events:
            with self.subTest(after=event.type, seq=event.seq):
                log = SessionLog.from_jsonl(SessionLog(agent.session.events[:event.seq]).to_jsonl())
                repair_session_log(log)
                self.assertEqual(repair_session_log(log), [])
                resumed = AgentLoop.from_session(ScriptedModel(), ToolRegistry(), log)
                history = [m for m in log.derive_messages() if isinstance(m, UserMessage) and m.source == "user"]
                expected = [first] if event.seq == 1 else [first, second]
                self.assertEqual(history + resumed.inbox.next_turn, expected)
                self.assertEqual(resumed.inbox._pending_claim, [])

    def test_merged_claim_committed_once_across_retries(self):
        model = ScriptedModel(script=[[StreamChunk(finish=Finish("error", "retry"))], reply(TextBlock("ok"))])
        agent = AgentLoop(model, ToolRegistry())
        agent.request_error.use(lambda *_: True)
        agent.inbox.inject_next_step(UserMessage("extra", "X"))
        agent.submit("A")
        merged = UserMessage("user-42", "X + A")
        agent.pre_step.use(lambda *_: PreStepDecision("enter", (merged,)))
        agent.run()
        log = SessionLog.from_jsonl(agent.session.to_jsonl())
        commits = [e for e in log.events if e.type == "step/input-committed"]
        self.assertEqual(len(commits), 1)
        self.assertEqual(commits[0].data["claimed_ids"], ("extra", "user-1"))
        self.assertEqual(commits[0].input_messages, (merged,))
        self.assertEqual(log.derive_messages().count(merged), 1)
        self.assertEqual(transcript(log.events)[0]["text"], merged.text)
        self.assertEqual(log.max_id_serial, 42)
        self.assertFalse(AgentLoop.from_session(ScriptedModel(), ToolRegistry(), log).inbox.has_pending)

    def test_rejected_and_empty_inputs_remain_settled_if_turn_end_is_missing(self):
        for kind in ("reject", "enter"):
            with self.subTest(kind=kind):
                agent = AgentLoop(ScriptedModel(), ToolRegistry())
                agent.pre_step.use(lambda *_: PreStepDecision(kind))
                agent.submit("A")
                second = agent.submit("B")
                agent.run()
                log = SessionLog(agent.session.events[:-1])
                repair_session_log(log)
                self.assertEqual(log.inbox_state.next_turn, [second])
                self.assertEqual(log.derive_messages(), [])

    def test_prepare_failure_returns_input_at_runtime_and_on_replay(self):
        agent = AgentLoop(ScriptedModel(), ToolRegistry())
        messages = [agent.submit("A"), agent.submit("B")]
        with patch.object(agent.model, "prepare", side_effect=RuntimeError("prepare failed")):
            with self.assertRaisesRegex(RuntimeError, "prepare failed"):
                agent.run()
        self.assertEqual(agent.inbox.next_turn, messages)
        self.assertEqual(SessionLog.from_jsonl(agent.session.to_jsonl()).inbox_state.next_turn, messages)

    def test_replay_distinguishes_rejected_single_vs_queued_followup(self):
        # 对应 ROADMAP 阶段二场景：提交 A 拒绝 A vs 提交 A 和 B 拒绝 A。
        agent_only_a = AgentLoop(ScriptedModel(), ToolRegistry())
        agent_only_a.pre_step.use(lambda payload, proceed: PreStepDecision("reject", reason="policy"))
        agent_only_a.submit("A")
        agent_only_a.run()

        agent_a_b = AgentLoop(ScriptedModel(), ToolRegistry())
        agent_a_b.pre_step.use(lambda payload, proceed: PreStepDecision("reject", reason="policy"))
        agent_a_b.submit("A")
        msg_b = agent_a_b.submit("B")
        agent_a_b.run()

        replayed_only_a = AgentLoop.from_session(
            ScriptedModel(),
            ToolRegistry(),
            SessionLog.from_jsonl(agent_only_a.session.to_jsonl()),
        )
        replayed_a_b = AgentLoop.from_session(
            ScriptedModel(),
            ToolRegistry(),
            SessionLog.from_jsonl(agent_a_b.session.to_jsonl()),
        )

        self.assertEqual(replayed_only_a.inbox.next_turn, [])
        self.assertEqual(replayed_a_b.inbox.next_turn, [msg_b])
        self.assertEqual(replayed_a_b.session.derive_messages(), [])
        self.assertEqual(replayed_a_b._next_turn, 1)
        next_msg = replayed_a_b.submit("C")
        self.assertEqual(next_msg.id, "user-3")

    def test_replay_restores_history_and_continues_turn_numbering(self):
        model = ScriptedModel(script=[
            reply(ToolCallBlock("c1", "read_file", {"path": "note.txt"})),
            reply(TextBlock("文件内容是 hello")),
        ])
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "note.txt").write_text("hello", encoding="utf-8")
            agent = AgentLoop(model, workspace_tools(root))
            run_agent(agent, "读取 note.txt")

            raw = agent.session.to_jsonl()
            restored_log = SessionLog.from_jsonl(raw)
            resumed_model = ScriptedModel(script=[reply(TextBlock("刚才读的是 note.txt"))])
            resumed = AgentLoop.from_session(resumed_model, workspace_tools(root), restored_log)

            self.assertEqual(resumed.session.derive_messages(), agent.session.derive_messages())
            with patch.object(resumed_model, "stream", wraps=resumed_model.stream) as stream:
                events = run_agent(resumed, "刚才读了什么文件？")

        sent = _api_messages(stream.call_args_list[0].args[0])
        self.assertEqual(
            [m["role"] for m in sent],
            ["system", "user", "user", "assistant", "tool", "user", "assistant", "user", "user"],
        )
        self.assertEqual(sent[4]["content"], "hello")
        turn_starts = [e for e in events if e.type == "turn/start"]
        self.assertEqual(turn_starts[0].data["turn"], 2)


class StorageAndRepairTests(unittest.TestCase):
    def test_jsonl_store_persists_and_resumes_without_api_key(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            workspace = base / "ws"
            workspace.mkdir()
            (workspace / "hello.py").write_text("print('hi')", encoding="utf-8")
            store = JsonlSessionStore(base / "sessions")

            header, session = store.create(workspace, provider="deepseek", model="deepseek-flash", session_id="s-001")
            store.attach(header.session_id, session)
            agent = AgentLoop(
                ScriptedModel(script=[reply(TextBlock("第一轮完成"))]),
                workspace_tools(workspace),
                session=session,
            )
            run_agent(agent, "你好")

            session_file = store.path_for("s-001")
            raw_text = session_file.read_text(encoding="utf-8")
            self.assertNotIn("secret-key", raw_text)
            self.assertEqual(len(store.list_sessions()), 1)
            self.assertEqual(store.list_sessions()[0].last_turn, 1)

            reopened_header, reopened_session = store.snapshot("s-001")
            session.close()
            self.assertEqual(reopened_header.workspace, str(workspace.resolve()))
            self.assertEqual(reopened_session.last_turn, 1)
            self.assertEqual(len(reopened_session.events), len(agent.session.events))

    def test_repair_closes_open_tool_batch_and_unstarted_claims(self):
        # 情况 1：turn/start 后、step/start 前崩溃，claim 必须回到 next-turn
        log_pre_step = SessionLog()
        msg = UserMessage("user-1", "未开步的输入")
        log_pre_step.append("agent/inbox/spliced", target="next-turn", start=0, removed_count=0, inserted=(msg,), outcome=None)
        log_pre_step.append("turn/start", turn=1)
        log_pre_step.append("agent/inbox/spliced", target="next-turn", start=0, removed_count=1, inserted=(), outcome="claimed")

        closers = open_turn_closers(log_pre_step.events)
        self.assertEqual([e.type for e in closers], ["agent/inbox/spliced", "turn/end"])
        self.assertEqual(closers[-1].data["reason"], "interrupted")

        # 情况 2：assistant 请求 3 个工具：第 1 个完成，第 2 个已开始未完成，第 3 个未开始
        log_tools = SessionLog()
        log_tools.append("turn/start", turn=1)
        log_tools.append("step/start", turn=1, step=1)
        log_tools.append(
            "assistant/message",
            turn=1,
            step=1,
            message=AssistantMessage(
                content=(
                    ToolCallBlock("c1", "read_file", {"path": "a"}),
                    ToolCallBlock("c2", "read_file", {"path": "b"}),
                    ToolCallBlock("c3", "read_file", {"path": "c"}),
                ),
                provider="scripted",
                model="scripted-chat",
            ),
        )
        log_tools.append("tool/call", turn=1, step=1, call_id="c1", name="read_file", arguments={"path": "a"})
        log_tools.append("tool/result", turn=1, step=1, call_id="c1", name="read_file", output="ok", is_error=False)
        log_tools.append("tool/call", turn=1, step=1, call_id="c2", name="read_file", arguments={"path": "b"})

        tool_closers = open_turn_closers(log_tools.events)
        self.assertEqual([e.type for e in tool_closers], ["tool/result", "tool/result", "step/end", "turn/end"])
        self.assertEqual(tool_closers[0].data["call_id"], "c2")
        self.assertEqual(tool_closers[0].data["recovery_code"], TOOL_OUTCOME_UNKNOWN)
        self.assertEqual(tool_closers[1].data["call_id"], "c3")
        self.assertEqual(tool_closers[1].data["recovery_code"], TOOL_NOT_STARTED)
        self.assertEqual(open_turn_closers(log_tools.events + tool_closers), [])

    def test_persisted_helpers_and_web_session_resume(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            workspace = base / "ws"
            workspace.mkdir()
            store = JsonlSessionStore(base / "sessions")

            header, agent = create_persisted_agent(store, workspace, "dummy-key", session_id="web-1")
            self.assertEqual(header.session_id, "web-1")
            agent.session.append("turn/start", turn=1)
            agent.session.append("turn/end", turn=1, reason="completed", detail="")
            agent.session.close()

            resumed_header, resumed_agent = resume_persisted_agent(store, "web-1", "new-key")
            self.assertEqual(resumed_header.session_id, "web-1")
            self.assertEqual(resumed_agent.session.last_turn, 1)
            resumed_agent.session.close()

            web = WebSession(base / "web_sessions")
            state = web.configure({"workspace": str(workspace), "apiKey": "dummy-key"})
            self.assertTrue(state["configured"])
            self.assertTrue(state["sessionId"])
            sessions = web.list_sessions()["sessions"]
            self.assertEqual(len(sessions), 1)
            web.disconnect()
            resumed_state = web.resume({"sessionId": state["sessionId"], "apiKey": "dummy-key"})
            self.assertTrue(resumed_state["configured"])
            self.assertEqual(resumed_state["sessionId"], state["sessionId"])
            web.disconnect()


class GuardAndCancelTests(unittest.TestCase):
    def test_cancel_aborts_mid_tool_batch_and_keeps_tool_results_paired(self):
        agent: AgentLoop

        def aborting_tool(_args):
            agent.cancel("user-stop")
            return ToolOutcome(output="first-done")

        tools = ToolRegistry()
        tools.register(ToolSpec("t1", "first", {"type": "object"}, aborting_tool))
        tools.register(ToolSpec("t2", "second", {"type": "object"}, lambda _args: ToolOutcome(output="should-not-run")))
        model = ScriptedModel(script=[
            [
                StreamChunk(block=ToolCallBlock("c1", "t1", {})),
                StreamChunk(block=ToolCallBlock("c2", "t2", {})),
                StreamChunk(finish=Finish("stop")),
            ]
        ])
        agent = AgentLoop(model, tools)
        with self.assertRaises(Cancellation):
            run_agent(agent, "执行两个工具")

        results = [e for e in agent.session.events if e.type == "tool/result"]
        self.assertEqual([r.data["call_id"] for r in results], ["c1", "c2"])
        self.assertFalse(results[0].data["is_error"])
        self.assertTrue(results[1].data["is_error"])
        self.assertEqual(agent.session.events[-1].type, "turn/end")
        self.assertEqual(agent.session.events[-1].data["reason"], "aborted")

    def test_max_steps_per_turn_stops_runaway_tool_loop(self):
        tools = ToolRegistry()
        tools.register(ToolSpec("ping", "ping", {"type": "object"}, lambda _args: ToolOutcome(output="pong")))
        model = ScriptedModel(script=[
            reply(ToolCallBlock("c1", "ping", {})),
            reply(ToolCallBlock("c2", "ping", {})),
            reply(ToolCallBlock("c3", "ping", {})),
        ])
        agent = AgentLoop(model, tools, max_steps_per_turn=2)
        events = run_agent(agent, "一直 ping")
        self.assertEqual(events[-1].type, "turn/end")
        self.assertEqual(events[-1].data["reason"], "error")
        self.assertIn("max steps", events[-1].data["detail"])

    def test_max_retries_caps_request_error_loop(self):
        model = ScriptedModel(script=[
            [StreamChunk(finish=Finish("error", "boom"))] for _ in range(5)
        ])
        agent = AgentLoop(model, ToolRegistry(), max_retries=2)
        agent.request_error.use(lambda _err, _next: True)
        with self.assertRaisesRegex(RuntimeError, "boom"):
            run_agent(agent, "测试重试上限")
        attempts = [e for e in agent.session.events if e.type == "assistant/attempt"]
        self.assertEqual(len(attempts), 3)


if __name__ == "__main__":
    unittest.main()
