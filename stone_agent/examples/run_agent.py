"""离线示例。运行 python3 -m stone_agent.examples.run_agent。"""

from stone_agent.demo import build_demo
from stone_agent.interaction import transcript
from stone_agent.runner import run_agent


def main() -> None:
    agent = build_demo()
    events = run_agent(agent, "读一下 README.md，用一句话说明这个循环在做什么。")
    for message in transcript(events):
        if message["role"] == "assistant":
            print(message["text"])


if __name__ == "__main__":
    main()
