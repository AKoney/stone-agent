"""离线示例。安装项目后运行 python3 examples/run_agent.py。"""

from stone_agent.core.runner import run_agent
from stone_agent.interfaces.interaction import transcript

if __package__:
    from .scripted_loop import build_demo
else:
    from scripted_loop import build_demo


def main() -> None:
    agent = build_demo()
    events = run_agent(agent, "读一下 README.md，用一句话说明这个循环在做什么。")
    for message in transcript(events):
        if message["role"] == "assistant":
            print(message["text"])


if __name__ == "__main__":
    main()
