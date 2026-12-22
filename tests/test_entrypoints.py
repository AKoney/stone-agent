import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import quickstart
from stone_agent.config import load_deepseek_config
from stone_agent.context.budget import ContextBudget, ContextBudgetExceeded
from stone_agent.interfaces import cli
from stone_agent.interfaces.web import WebSession
from stone_agent.messages import TextBlock, ToolCallBlock
from stone_agent.providers import StreamChunk, TokenUsage
from stone_agent.providers.deepseek import DEFAULT_CONTEXT_BUDGET, DeepSeekModel
from stone_agent.session.storage import JsonlSessionStore


class EntrypointTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.config = self.root / "settings.json"
        self.config.write_text(json.dumps({
            "api_key": "file-key",
            "model": "deepseek-v4-pro",
            "context_budget": {"window": 4096, "reserved_output": 456, "safety_margin": 128},
        }), encoding="utf-8")

    def test_budget_config_and_endpoint_defaults(self):
        self.assertEqual(load_deepseek_config(self.config)["context_budget"], ContextBudget(4096, 456, 128))
        official = DeepSeekModel("dummy", "deepseek-flash")
        custom = DeepSeekModel("dummy", "deepseek-flash", "https://example.org")
        self.assertEqual(official.context_budget, DEFAULT_CONTEXT_BUDGET)
        self.assertIsNone(custom.context_budget)
        for raw in [True, {}, {"window": 1}, {"window": 10, "reserved_output": 1, "typo": 2}]:
            self.config.write_text(json.dumps({"context_budget": raw}), encoding="utf-8")
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, "context_budget"):
                load_deepseek_config(self.config)

    def test_quickstart_reads_stdin_and_uses_selected_workspace(self):
        (self.root / "note.txt").write_text("only here", encoding="utf-8")
        args = ["quickstart.py", "--workspace", str(self.root), "--config", str(self.config)]
        replies = [
            [StreamChunk(block=ToolCallBlock("a", "read_file", {"path": "note.txt"}))],
            [StreamChunk(block=TextBlock("answer"), usage=TokenUsage(111, 8))],
        ]
        stdout, stderr = io.StringIO(), io.StringIO()
        with (
            patch.dict(os.environ, {"DEEPSEEK_API_KEY": "env-key"}),
            patch.object(sys, "argv", args), patch.object(sys, "stdin", io.StringIO("first\nsecond\n")),
            patch.object(DeepSeekModel, "stream", autospec=True, side_effect=replies) as stream,
            redirect_stdout(stdout), redirect_stderr(stderr),
        ):
            self.assertEqual(quickstart.main(), 0)
        model, request = stream.call_args.args
        self.assertEqual(model._api_key, "env-key")
        self.assertEqual(request.model, "deepseek-v4-pro")
        self.assertEqual(request.max_output_tokens, 456)
        self.assertEqual(request.messages[1].text, "first\nsecond")
        self.assertIn(("a", "read_file", "only here"), request.messages)
        self.assertEqual(stdout.getvalue(), "answer\n")
        self.assertIn("实际输入 111，输出 8", stderr.getvalue())
        self.assertNotIn("env-key", stdout.getvalue() + stderr.getvalue())

    def test_cli_resume_rechecks_pending_input_with_updated_budget(self):
        session_dir = self.root / "sessions"
        common = ["stone-agent", "--session-dir", str(session_dir), "--config", str(self.config), "--show-usage"]
        stdout, stderr = io.StringIO(), io.StringIO()
        with (
            patch.dict(os.environ, {"DEEPSEEK_API_KEY": ""}),
            patch.object(DeepSeekModel, "stream", return_value=[StreamChunk(block=TextBlock("done"))]) as stream,
            redirect_stdout(stdout), redirect_stderr(stderr),
        ):
            with (
                patch.object(sys, "argv", common + ["--workspace", str(self.root)]),
                patch.object(sys, "stdin", io.StringIO("石" * 5000 + "\n")),
            ):
                self.assertEqual(cli.main(), 1)
            stream.assert_not_called()
            session_id = JsonlSessionStore(session_dir).list_sessions()[0].session_id
            self.assertIn(f"--resume {session_id}", stderr.getvalue())
            self.assertIn("/continue", stderr.getvalue())
            settings = json.loads(self.config.read_text(encoding="utf-8"))
            settings["context_budget"]["window"] = 12000
            self.config.write_text(json.dumps(settings), encoding="utf-8")
            with (
                patch.object(sys, "argv", common + ["--resume", session_id]),
                patch.object(sys, "stdin", io.StringIO("/continue\n")),
            ):
                self.assertEqual(cli.main(), 0)
        stream.assert_called_once()
        self.assertEqual(stdout.getvalue(), "done\n")
        self.assertIn("11,416", stderr.getvalue())

    def test_web_reports_budget_and_clears_old_usage(self):
        web = WebSession(self.root / "sessions")
        self.addCleanup(web.disconnect)
        web.configure({
            "workspace": str(self.root), "apiKey": "dummy",
            "contextBudget": {"window": 4096, "reserved_output": 512},
        })
        with patch.object(DeepSeekModel, "stream", return_value=[
            StreamChunk(block=TextBlock("ok"), usage=TokenUsage(111, 8)),
        ]) as stream:
            state = web.chat({"message": "hi"})
            self.assertIn("实际输入 111", state["contextSummary"])
            with self.assertRaises(ContextBudgetExceeded):
                web.chat({"message": "石" * 5000})
            stream.assert_called_once()
        summary = web.status()["contextSummary"]
        self.assertIn("3,584", summary)
        self.assertNotIn("实际输入", summary)
        self.assertEqual(web.disconnect()["contextSummary"], "")
