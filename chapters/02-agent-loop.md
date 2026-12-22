# 02 · 从 submit 到 turn/end

先读 [runner.py](../src/stone_agent/core/runner.py)。网页和命令行都使用 `run_agent()`。

```python
start = len(agent.session.events)
agent.submit(message)
agent.run()
return agent.session.events[start:]
```

`submit()` 只负责提交消息。`run()` 在收件箱有待处理输入时启动循环。队列清空后再次调用 `run()` 会直接返回，既不创建新轮次，也不请求模型。最后一行把本次新增的事件交给调用方，之前的历史仍保存在同一个会话中。

## 两层循环分别做什么

在 [loop.py](../src/stone_agent/core/loop.py) 中，`run()` 控制是否开启下一轮，`_run_steps()` 内部的 `while True` 控制同一轮是否继续执行。一个 Turn 从 `turn/start` 到 `turn/end`，每个 Step 从 `step/start` 到 `step/end`。Step 编号在新一轮从 1 开始。

```mermaid
flowchart TD
    A["submit → next_turn"] --> B["开始 Turn"]
    B --> C["claim 领取输入，执行 pre_step"]
    C -->|准入| D["step/start → 准备模型请求"]
    D --> E["step/input-committed → 构造请求快照"]
    E --> F["记录 assistant 消息"]
    F --> G{"需要工具吗？"}
    G -->|是| H["执行工具，结果写入 Session"]
    H --> I["step/end"]
    G -->|否| I
    I --> J{"需要模型处理工具结果，或有补充输入？"}
    J -->|是| C
    J -->|否| K["执行 turn_stopping Hook"]
    K -->|追加输入| C
    K -->|没有追加| L["turn/end"]
    L -->|仍有待处理输入| B
```

图中画出正常执行路径。首次进入时如果没有获准提交的消息，循环可以在调用模型前结束。处理普通工具结果的后续步骤允许领取为空。模型请求遇到可恢复的故障时，[重试策略](../src/stone_agent/policies/retry.py)在当前 Step 内安排下一次尝试，等待期间可以取消。

观察日志中的 `assistant/attempt` 和 `assistant/retry`。前者记录失败及错误类别，后者表示已安排等待。等待期间若取消，不会再发起请求。两类事件都不会进入模型看到的消息历史。

当模型持续发出相同的工具调用时，[重复检测](../src/stone_agent/policies/guard.py)在每步结束后比较整批参数与结果。连续达到阈值后写入 `guard/stop`，再以 `turn/end(blocked)` 结束本轮。队列里的后续消息保留到下次运行。

## 在调试器里跟一次

运行 `python examples/scripted_loop.py`，给以下位置加断点。

| 断点 | 看什么 |
| --- | --- |
| `AgentLoop.submit` | 两次提交都发生在 `run()` 之前。此时第一轮还没有开始。 |
| `_pre_step` | 第一轮首步只领取第一条普通输入，第二条仍在 `next_turn`。 |
| `_step` | 第一批工具执行后返回 `None`，当前轮还要把结果交给模型。 |
| `turn_stopping.dispatch` | 确认没有新注入的消息后，当前轮才结束。 |

比较脚本末尾的拒绝示例。被拒绝的 Turn 仍有开始和结束事件，但没有 `step/start`。这说明轮次和模型请求并非一一对应。

## 源码阅读路线

| 顺序 | 文件 | 建议带着什么问题读 |
| --- | --- | --- |
| 01 | [runner.py](../src/stone_agent/core/runner.py) | 谁先调用 `submit()`，谁启动 `run()`？ |
| 02 | [loop.py](../src/stone_agent/core/loop.py) | 外层怎样开启 Turn，内层怎样决定继续 Step？ |
| 03 | [inbox.py](../src/stone_agent/core/inbox.py) | 输入何时被领取、确认，开步前抛异常又如何退回？ |
| 04 | [projection.py](../src/stone_agent/session/projection.py) | 哪些事件能成为下一次请求中的消息？ |
| 05 | [base.py](../src/stone_agent/providers/base.py) · [deepseek.py](../src/stone_agent/providers/deepseek.py) | 如何把模型响应还原成文本和工具调用？ |
| 06 | [executor.py](../src/stone_agent/tools/executor.py) · [workspace.py](../src/stone_agent/tools/workspace.py) | 工具参数、返回值和错误如何传回模型？ |
| 07 | [hooks.py](../src/stone_agent/extensions/hooks.py) · [Hook 示例](03-inbox.md) | 如何在不改动主循环的情况下观察或追加输入？ |

---

[返回首页](../README.zh-CN.md) · [上一章](01-getting-started.md) · [下一章](03-inbox.md)
