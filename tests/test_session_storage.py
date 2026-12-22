import io
import os
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from stone_agent.core.loop import AgentLoop
from stone_agent.interfaces import cli
from stone_agent.interfaces.interaction import resume_persisted_agent, transcript
from stone_agent.interfaces.web import WebSession
from stone_agent.messages import ToolCallBlock, UserMessage
from stone_agent.providers import Finish, ScriptedModel, StreamChunk
from stone_agent.session import SessionLog
from stone_agent.session.storage import JsonlSessionStore, SessionBusyError, _JsonlWriter
from stone_agent.tools import ToolOutcome, ToolRegistry, ToolSpec


class SessionStorageTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.store = JsonlSessionStore(self.root / "sessions")
        self.path = self.store.path_for("test")

    def create(self, name="test"):
        header, log = self.store.create(self.root, provider="deepseek", model="deepseek-flash", session_id=name)
        self.addCleanup(log.close)
        return header, log

    def reopen(self, name="test"):
        header, log = self.store.open(name)
        self.addCleanup(log.close)
        return header, log

    def test_exclusive_writer_same_process_and_read_only_live_snapshot(self):
        _, log = self.create()
        detach = self.store.attach("test", log)
        log.append("turn/start", turn=1)
        other = JsonlSessionStore(self.store.root)
        original = self.path.read_bytes()
        with self.assertRaisesRegex(SessionBusyError, "占用"):
            other.open("test")
        _, view = other.open("test", repair=False)
        self.assertEqual(view.events, log.events)
        with self.assertRaises(RuntimeError):
            view.append("turn/end", turn=1)
        with self.assertRaises(ValueError):
            other.attach("test", view)
        self.assertEqual(other.list_sessions()[0].event_count, 1)
        self.assertEqual(self.path.read_bytes(), original)
        self.create("independent")
        detach()
        with self.assertRaises(RuntimeError):
            log.append("turn/end", turn=1)
        _, resumed = self.reopen()
        self.assertEqual(resumed.events[-1].data["reason"], "interrupted")
        self.assertEqual(resumed.append("turn/start", turn=2).seq, 3)

    def test_other_process_cannot_write_until_close_and_crash_releases_lock(self):
        _, log = self.create()
        script = """
import os, sys
from pathlib import Path
from stone_agent.session.storage import JsonlSessionStore, SessionBusyError
try:
    _, log = JsonlSessionStore(Path(sys.argv[1])).open("test")
except SessionBusyError:
    sys.exit(42)
log.append("turn/start", turn=1)
os._exit(0)
"""
        command = [sys.executable, "-B", "-c", script, str(self.store.root)]
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
        for expected in (42, 0):
            result = subprocess.run(command, env=env, timeout=10, capture_output=True, text=True)
            self.assertEqual(result.returncode, expected, result.stderr)
            log.close()
        _, resumed = self.reopen()
        self.assertEqual([e.type for e in resumed.events], ["turn/start", "turn/end"])

    def test_threads_share_one_sequence_and_invalid_splice_never_reaches_disk(self):
        _, log = self.create()
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda i: log.append("note", number=i), range(50)))
        with self.assertRaises(ValueError):
            log.append("agent/inbox/spliced", target="next-turn", start=1, removed_count=1)
        self.assertEqual([e.seq for e in log.events], list(range(1, 51)))
        self.assertEqual(self.store.snapshot("test")[1].events, log.events)

    def test_failed_input_write_stops_before_model_and_leaves_claim_recoverable(self):
        _, log = self.create()
        model = ScriptedModel()
        agent = AgentLoop(model, ToolRegistry(), session=log)
        first = agent.submit("A")
        second = agent.submit("B")
        observed = []
        log.subscribe(observed.append)
        original_write = _JsonlWriter.write

        def fail_commit(writer, event):
            if event.type == "step/input-committed":
                raise OSError("disk full")
            original_write(writer, event)

        with patch.object(_JsonlWriter, "write", fail_commit), patch.object(model, "stream") as stream:
            with self.assertRaisesRegex(OSError, "disk full"):
                agent.run()
            stream.assert_not_called()
        self.assertTrue(log.closed)
        self.assertEqual(log.events[-1].type, "system/message")
        self.assertEqual(observed, log.events[2:])
        self.assertNotIn(first, log.derive_messages())
        self.assertEqual(log.events, self.store.snapshot("test")[1].events)
        _, resumed = self.reopen()
        self.assertEqual(resumed.inbox_state.next_turn, [first, second])
        resumed.close()
        repaired = self.path.read_bytes()
        self.assertEqual(self.reopen()[1].events, resumed.events)
        self.assertEqual(self.path.read_bytes(), repaired)

    def test_failed_tool_start_never_dispatches_tool(self):
        _, log = self.create()
        calls = []
        tools = ToolRegistry()
        tools.register(ToolSpec("t", "test", {}, lambda args: calls.append(args) or ToolOutcome("ok")))
        model = ScriptedModel(script=[[
            StreamChunk(block=ToolCallBlock("call", "t", {})), StreamChunk(finish=Finish("stop")),
        ]])
        agent = AgentLoop(model, tools, session=log)
        agent.submit("execute")
        original_write = _JsonlWriter.write

        def fail_tool(writer, event):
            if event.type == "tool/call":
                raise OSError("cannot start")
            original_write(writer, event)

        with patch.object(_JsonlWriter, "write", fail_tool):
            with self.assertRaisesRegex(OSError, "cannot start"):
                agent.run()
        self.assertEqual(calls, [])
        _, resumed = self.reopen()
        results = [e for e in resumed.events if e.type == "tool/result"]
        self.assertEqual(results[0].data["recovery_code"], "TOOL_NOT_STARTED")
        self.assertEqual(self.store.list_sessions()[0].preview, "execute")

    def test_tool_start_and_result_sync_bracket_dispatch(self):
        _, log = self.create()
        order = []
        sync = os.fsync

        def record_sync(fd):
            sync(fd)
            order.append(self.store.snapshot("test")[1].events[-1].type)

        def execute(_args):
            order.append("execute")
            return ToolOutcome("done", concludes_turn=True)

        tools = ToolRegistry()
        tools.register(ToolSpec("t", "test", {}, execute))
        model = ScriptedModel(script=[[
            StreamChunk(block=ToolCallBlock("call", "t", {})), StreamChunk(finish=Finish("stop")),
        ]])
        agent = AgentLoop(model, tools, session=log)
        agent.submit("execute")
        with patch("stone_agent.session.storage.os.fsync", side_effect=record_sync):
            agent.run()
        self.assertEqual(order, ["tool/call", "execute", "tool/result"])

    def test_short_write_is_not_published_or_silently_retried(self):
        _, log = self.create()
        write = os.write
        with patch("stone_agent.session.storage.os.write", side_effect=lambda fd, data: write(fd, data[:8])):
            with self.assertRaisesRegex(OSError, "第 2 行"):
                log.append("turn/start", turn=1)
        self.assertTrue(log.closed)
        self.assertEqual(log.events, [])
        self.assertEqual(self.store.snapshot("test")[1].events, [])
        with self.assertRaisesRegex(ValueError, "第 2 行"):
            self.store.open("test")

    def test_readers_ignore_partial_utf8_tail_writers_refuse_corruption(self):
        _, log = self.create()
        log.append("turn/start", turn=1)
        log.close()
        prefix = self.path.read_bytes()
        self.path.write_bytes(prefix + b'{"text":"\xe4')
        self.assertEqual(self.store.snapshot("test")[1].events, log.events)
        for suffix in (
            b'{"text":"\xe4', b"bad\n{}\n", b'{"seq":1,"type":"note"}\n',
            b'{"seq":2,"type":"tool/result"}\n', b'{"seq":2,"type":"agent/inbox/spliced"}\n',
        ):
            with self.subTest(suffix=suffix):
                self.path.write_bytes(prefix + suffix)
                with self.assertRaisesRegex(ValueError, "第 3 行"):
                    self.store.open("test")
                self.assertEqual(self.path.read_bytes(), prefix + suffix)
        self.path.write_bytes(prefix)
        self.reopen()

    def test_v1_upgrade_failure_keeps_original_and_releases_lock(self):
        header, log = self.create()
        log.close()
        raw = (replace(header, format_version=1).to_json() + "\n").encode("utf-8")
        self.path.write_bytes(raw)
        with patch.object(Path, "replace", side_effect=OSError("replace failed")):
            with self.assertRaisesRegex(OSError, "replace failed"):
                self.store.open("test")
        self.assertEqual(self.path.read_bytes(), raw)
        self.assertEqual(self.reopen()[0].format_version, 2)

    def test_v1_partial_batch_preserves_originals_for_review_and_can_continue(self):
        header, log = self.create()
        log.close()
        legacy = SessionLog()
        batch = (UserMessage("user-1", "A"), UserMessage("user-2", "B"))
        legacy.append("agent/inbox/spliced", target="next-step", start=0, inserted=batch)
        legacy.append("turn/start", turn=1)
        legacy.append("agent/inbox/spliced", target="next-step", start=0, removed_count=2, outcome="claimed")
        legacy.append("step/start", turn=1, step=1)
        legacy.append("user/message", turn=1, step=1, message=UserMessage("user-3", "merged"))
        raw = replace(header, format_version=1).to_json() + "\n" + legacy.to_jsonl()
        self.path.write_text(raw, encoding="utf-8")
        self.assertEqual(self.store.snapshot("test")[0].format_version, 1)
        self.assertEqual(self.path.read_text(encoding="utf-8"), raw)
        upgraded, session = self.reopen()
        self.assertEqual(upgraded.format_version, 2)
        self.assertIn(legacy.to_jsonl(), self.path.read_text(encoding="utf-8"))
        self.assertEqual(session.derive_messages(), [UserMessage("user-3", "merged")])
        self.assertEqual(session.inbox_state.next_turn, [])
        self.assertIn("A\nB", transcript(session.events)[-1]["text"])
        agent = AgentLoop(ScriptedModel(script=[[StreamChunk(finish=Finish("stop"))]]), ToolRegistry(), session=session)
        agent.submit("C")
        agent.run()
        session.close()
        self.assertEqual(self.reopen()[1].events, session.events)

    def test_cli_resume_waits_for_input_and_releases_lock_on_eof(self):
        _, log = self.create()
        question = AgentLoop(ScriptedModel(), ToolRegistry(), session=log).submit("A")
        log.close()
        args = ["stone-agent", "--resume", "test", "--session-dir", str(self.store.root)]
        with patch.dict(os.environ, DEEPSEEK_API_KEY="dummy"), patch.object(sys, "argv", args), \
                patch.object(sys, "stdin", io.StringIO()), patch.object(sys, "stderr", io.StringIO()), \
                patch.object(AgentLoop, "run") as run:
            self.assertEqual(cli.main(), 0)
            run.assert_not_called()
        self.assertEqual(self.reopen()[1].inbox_state.next_turn, [question])

    def test_web_switch_disconnect_and_failed_agent_creation_release_locks(self):
        web = WebSession(self.store.root)
        self.addCleanup(web.disconnect)
        data = {"workspace": str(self.root), "apiKey": "dummy"}
        first = web.configure(data)["sessionId"]
        with self.assertRaises(SessionBusyError):
            resume_persisted_agent(self.store, first, "dummy")
        second = web.configure(data)["sessionId"]
        with patch("stone_agent.interfaces.interaction.create_agent", side_effect=ValueError("model")):
            with self.assertRaisesRegex(ValueError, "model"):
                resume_persisted_agent(self.store, first, "dummy")
        web.resume({"sessionId": first, "apiKey": "dummy"})
        self.reopen(second)
        web.disconnect()
        self.reopen(first)
