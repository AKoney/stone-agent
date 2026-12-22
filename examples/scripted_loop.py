"""离线走一遍：两条用户消息，第一条触发工具，第二条留到下一轮。"""

from __future__ import annotations

from stone_agent.core.lifecycle import PreStepDecision
from stone_agent.core.loop import AgentLoop
from stone_agent.messages import TextBlock, ToolCallBlock
from stone_agent.providers import Finish, ScriptedModel, StreamChunk
from stone_agent.tools import ToolOutcome, ToolRegistry, ToolSpec


def build_demo() -> AgentLoop:
    def read_file(arguments: dict) -> ToolOutcome:
        path = arguments["path"]
        return ToolOutcome(output=f"{path}\n\n这是一份学习用的说明：循环先记日志，再问模型。")

    tools = ToolRegistry()
    tools.register(ToolSpec(
        name="read_file",
        description="读取工作区里的一个文本文件",
        parameters={"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
        run=read_file,
    ))
    model = ScriptedModel(script=[
        [
            StreamChunk(block=ToolCallBlock(id="call-1", name="read_file", arguments={"path": "README.md"})),
            StreamChunk(finish=Finish("stop")),
        ],
        [
            StreamChunk(block=TextBlock("README 说明：先把输入写入会话日志，再从日志构造下一次模型请求。")),
            StreamChunk(finish=Finish("stop")),
        ],
        [
            StreamChunk(block=TextBlock("第二条消息不调用工具，这一轮在模型回复后结束。")),
            StreamChunk(finish=Finish("stop")),
        ],
    ])
    loop = AgentLoop(model, tools)

    def trace_pre_step(payload, next_listener):
        print(f"  live  agent/pre-step  turn={payload.turn} step={payload.step} claimed={len(payload.messages)}")
        return next_listener()

    loop.pre_step.use(trace_pre_step)
    return loop


def format_log(loop: AgentLoop) -> str:
    lines: list[str] = []
    for event in loop.session.events:
        if event.type == "assistant/message":
            parts = []
            for block in event.data["message"].content:
                if isinstance(block, TextBlock):
                    parts.append(block.text)
                else:
                    parts.append(f"tool {block.name} {block.arguments}")
            lines.append(f"{event.seq:02d}  assistant/message  {' | '.join(parts)}")
        elif event.input_messages:
            for message in event.input_messages:
                lines.append(f"{event.seq:02d}  {event.type}  [{message.source}] {message.text}")
        elif event.type == "system/message":
            lines.append(f"{event.seq:02d}  system/message  {event.data['message'].text}")
        elif event.type == "tool/result":
            lines.append(f"{event.seq:02d}  tool/result  {event.data['name']} → {event.data['output'].splitlines()[0]}")
        elif event.type == "tool/call":
            lines.append(f"{event.seq:02d}  tool/call  {event.data['name']} {event.data['arguments']}")
        elif event.type == "turn/end":
            lines.append(f"{event.seq:02d}  turn/end  {event.data['reason']} {event.data['detail']}".rstrip())
        else:
            extra = " ".join(f"{key}={value}" for key, value in event.data.items())
            lines.append(f"{event.seq:02d}  {event.type}  {extra}".rstrip())
    return "\n".join(lines)


def run_happy_path() -> None:
    loop = build_demo()
    loop.submit("读一下 README.md，用一句话说明这个循环在做什么")
    loop.submit("那第二条消息会开新轮次吗？")
    loop.run()
    print(format_log(loop))


def run_rejected_turn() -> None:
    """pre-step 拒绝时写 turn/end=blocked，并且不出现 step/start。"""
    loop = AgentLoop(ScriptedModel(), ToolRegistry())

    def reject(payload, next_listener):
        del payload, next_listener
        return PreStepDecision("reject", reason="policy")

    loop.pre_step.use(reject)
    loop.submit("这条消息会被拒绝")
    loop.run()
    print("--- reject ---")
    print(format_log(loop))


if __name__ == "__main__":
    run_happy_path()
    print()
    run_rejected_turn()
