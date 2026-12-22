"""公开导入、独立回放和可安装资源的回归检查。"""

import subprocess
import sys
import unittest
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory

from stone_agent.core import AgentLoop, run_agent
from stone_agent.interfaces.web import ASSETS
from stone_agent.messages import TextBlock
from stone_agent.providers import Finish, ScriptedModel, StreamChunk
from stone_agent.session import SessionLog
from stone_agent.tools import ToolRegistry


class PackageLayoutTests(unittest.TestCase):
    def test_legacy_names_reference_canonical_implementations(self):
        modules = [
            ("loop", "core.loop", "AgentLoop"),
            ("loop", "core.lifecycle", "PreStepDecision"),
            ("loop", "core.cancellation", "Cancellation"),
            ("runner", "core.runner", "run_agent"),
            ("inbox", "core.inbox", "Inbox"),
            ("messages", "session.log", "SessionLog"),
            ("messages", "session.codec", "event_from_json"),
            ("messages", "session.events", "SessionEvent"),
            ("repair", "session.repair", "repair_session_log"),
            ("storage", "session.storage", "JsonlSessionStore"),
            ("model", "providers.base", "LanguageModel"),
            ("model", "providers.scripted", "ScriptedModel"),
            ("deepseek", "providers.deepseek", "DeepSeekModel"),
            ("tools", "tools.registry", "ToolRegistry"),
            ("workspace", "tools.workspace", "workspace_tools"),
            ("hooks", "extensions.hooks", "Waterfall"),
            ("cli", "interfaces.cli", "main"),
            ("interaction", "interfaces.interaction", "create_agent"),
            ("web", "interfaces.web", "WebSession"),
        ]
        self.assertIs(import_module("stone_agent").AgentLoop, AgentLoop)
        for old, new, name in modules:
            with self.subTest(name=name):
                self.assertIs(
                    getattr(import_module(f"stone_agent.{old}"), name),
                    getattr(import_module(f"stone_agent.{new}"), name),
                )

    def test_replay_does_not_load_runtime_providers_tools_or_ui(self):
        script = """
import sys
from stone_agent.session import SessionLog
from stone_agent.session.repair import repair_session_log
log = SessionLog.from_jsonl('{"seq":1,"type":"turn/start","data":{"turn":1}}')
repair_session_log(log)
assert log.events[-1].data["reason"] == "interrupted"
for package in ("core", "providers", "tools", "interfaces"):
    assert "stone_agent." + package not in sys.modules, package
"""
        subprocess.run([sys.executable, "-B", "-c", script], check=True, timeout=10)

    def test_scripted_provider_and_session_round_trip(self):
        model = ScriptedModel(script=[[StreamChunk(block=TextBlock("ok")), StreamChunk(finish=Finish("stop"))]])
        agent = AgentLoop(model, ToolRegistry())
        events = run_agent(agent, "hello")
        commits = [event for event in events if event.type == "step/input-committed"]
        self.assertEqual(len(commits), 1)
        self.assertEqual([m.text for m in commits[0].input_messages], ["hello", "当前模型：scripted/scripted-chat"])
        restored = SessionLog.from_jsonl(agent.session.to_jsonl())
        self.assertEqual(restored.events, events)
        self.assertEqual(restored.derive_messages(), agent.session.derive_messages())

    def test_workspace_policy_keeps_paths_inside_root(self):
        from stone_agent.policies.permission import resolve_workspace_path

        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            self.assertEqual(resolve_workspace_path(root, "note.txt"), root / "note.txt")
            with self.assertRaises(ValueError):
                resolve_workspace_path(root, "../outside")
            (root / "link").symlink_to(root.parent, target_is_directory=True)
            with self.assertRaises(ValueError):
                resolve_workspace_path(root, "link/outside")

    def test_web_resources_available_as_package_data(self):
        for name in ("index.html", "app.css", "app.js", "logo.png"):
            with self.subTest(name=name):
                self.assertTrue((ASSETS / name).read_bytes())
