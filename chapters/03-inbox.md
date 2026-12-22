# 03 · Inbox 与 Hook

[Inbox](../src/stone_agent/core/inbox.py) 保存尚待处理的输入。`next_turn` 装普通请求，`next_step` 装补充输入，`_pending_claim` 暂存已经领走但还没确认的消息。三个列表里放的都是消息对象。

## 从提交到确认

用 B 表示用户提交的「读取 core/runner.py」，用 X 表示 Hook 追加的追问。表格按操作完成后的状态记录。

| 时点 | `next_step` | `next_turn` | `_pending_claim` |
| --- | --- | --- | --- |
| 提交 B 之前 | `[]` | `[]` | `[]` |
| `submit(B)` | `[]` | `[B]` | `[]` |
| `claim("next-turn")` 返回 `[B]` | `[]` | `[]` | `[B]` |
| 写入 `step/start` | `[]` | `[]` | `[B]` |
| 写入 `step/input-committed` | `[]` | `[]` | `[]` |
| 下一步 `claim("next-step")` 返回 `[]` | `[]` | `[]` | `[]` |

`claimed` 是 `claim()` 的返回值。`_admit_input()` 在请求准备完成后提交领取 ID 和准入消息。[会话投影](../src/stone_agent/session/projection.py) 根据同一条事件更新历史并清除领取记录。

每次领取先取走全部 `next_step`。仅当目标为 `next-turn` 时，再取 `next_turn` 队首的一条。上一步的工具结果不占用这两个队列。

## 如果输入提交前出现异常

下面是模拟情况。在领取 B 后、写入 `step/start` 前让 `pre_step` 抛出异常，[_turn()](../src/stone_agent/core/loop.py) 会调用 `return_claims()`。`queued` 是两条队列已有的消息 ID 集合，`returning` 是去重后需要退回的消息列表。

| 执行位置 | `queued` | `returning` | `next_turn` | `_pending_claim` |
| --- | --- | --- | --- | --- |
| 刚领取 B | — | — | `[]` | `[B]` |
| 收集两个队列的 ID | `set()` | — | `[]` | `[B]` |
| 按 ID 筛选 | `set()` | `[B]` | `[]` | `[B]` |
| 写入退回事件，同时更新队列和领取记录 | `set()` | `[B]` | `[B]` | `[]` |

「—」表示局部变量还没有计算。如果同一条 B 已被重新放回队列，`queued` 会包含 B 的 ID，`returning` 便为空。这里按 ID 去重，相同文字也可以来自两次独立提交。当前简化实现会把需要退回的消息统一放入 `next_turn`。

如果 Hook 明确拒绝 B，或在首步把输入清空，循环会调用 `settle_claim()` 清除本次领取记录并暂停。下次调用 `run()` 时，队列里的下一条消息可以继续执行。

## 如何在同一轮追加 X

在[对话模板](../examples/template.py)中创建 `agent` 后、提交问题前，可以注册一个 [Hook](../src/stone_agent/extensions/hooks.py)。同一轮可能多次触发收尾检查，下面用 `pending` 确保 X 只注入一次。

```python
from stone_agent.messages import UserMessage

pending = [UserMessage(agent.ids.next("context"), "请补充说明工具结果的来源。", source="runtime-context")]

def add_clarification(payload):
    if pending:
        payload.inbox.inject_next_step(pending.pop())

agent.turn_stopping.use(add_clarification)
```

1. 回答原问题后，`turn_stopping` 把 X 放入 `next_step`。
2. 循环再次检查队列，继续当前 Turn。
3. 下一步领取 X，确认后将它作为 `user` 消息写入 Session。

「Hook 注入」描述的是消息如何进入执行流程。单看模型请求中的 `role: user`，无法区分用户主动提交和这次注入。

---

[返回首页](../README.zh-CN.md) · [上一章](02-agent-loop.md) · [下一章](04-session-tools.md)
