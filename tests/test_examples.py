import unittest
from pathlib import Path
from unittest.mock import patch

from examples import five_turn_dialogue as demo
from stone_agent.messages import TextBlock
from stone_agent.model import Finish, StreamChunk


class FiveTurnTests(unittest.TestCase):
    def test_workspace_excludes_local_config(self):
        root = Path(__file__).resolve().parents[1]
        self.assertEqual(demo.DEFAULT_CONFIG, root / "deepseek.config.json")
        self.assertEqual(demo.WORKSPACE, root / "src" / "stone_agent")
        for filename in ("__main__.py", "runner.py", "loop.py", "inbox.py"):
            self.assertTrue((demo.WORKSPACE / filename).is_file())

    def test_fourth_turn_injects_one_follow_up_without_network(self):
        def respond(request):
            yield StreamChunk(block=TextBlock("已回答"))
            yield StreamChunk(finish=Finish("stop"))

        with patch.object(demo.DeepSeekModel, "stream", side_effect=respond):
            trace = demo.build_trace("test-only", {"model": "deepseek-flash"})

        turns = trace["turns"]
        self.assertEqual([len(t["claims"]) for t in turns], [1, 1, 1, 2, 1])
        follow_up = turns[3]["claims"][1]
        self.assertEqual(follow_up["target"], "next-step")
        self.assertEqual(follow_up["claimed"][0]["source"], "runtime-context")
        messages = turns[3]["model_requests"][1]["new_messages"]
        self.assertEqual([m["role"] for m in messages], ["assistant", "user"])
        self.assertEqual(messages[-1]["content"], follow_up["claimed"][0]["text"])
