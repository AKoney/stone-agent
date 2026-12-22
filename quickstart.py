"""Run one question against a read-only workspace.

After installing with `python -m pip install -e .`, set DEEPSEEK_API_KEY and run
`python quickstart.py --workspace ./src "What does this package do?"`.
Use --config deepseek.config.example.json to customize the model and budget.
"""

import argparse
import sys
from pathlib import Path

from stone_agent.config import agent_options
from stone_agent.core import run_agent
from stone_agent.interfaces.interaction import context_summary, create_agent, transcript


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, help="Local JSON file with API and model settings")
    parser.add_argument("--workspace", required=True, type=Path, help="Directory the agent can read")
    parser.add_argument("prompt", nargs="?", help="Question to ask, defaults to standard input")
    args = parser.parse_args()

    workspace = args.workspace.expanduser().resolve()
    if not workspace.is_dir():
        parser.error(f"Workspace directory not found: {workspace}")
    try:
        options = agent_options(args.config)
        if not options["api_key"]:
            parser.error("Set DEEPSEEK_API_KEY or supply a local --config with api_key")
        prompt = args.prompt
        if prompt is None:
            prompt = input("Question> ") if sys.stdin.isatty() else sys.stdin.read()
        if not prompt.strip():
            parser.error("Please provide a question")

        agent = create_agent(workspace, **options)
        events = run_agent(agent, prompt.strip())
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")
    except (EOFError, KeyboardInterrupt):
        return 130

    for message in transcript(events):
        if message["role"] == "assistant":
            print(message["text"])
        elif message["role"] == "system":
            print(message["text"], file=sys.stderr)
    if summary := context_summary(events):
        print(summary, file=sys.stderr)
    return 0 if events[-1].data["reason"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
