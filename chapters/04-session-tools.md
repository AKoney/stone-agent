# 04 · Session 与工具结果

上一章的 B 已经被确认，Inbox 里什么都没有。如果模型这时要求读取文件，下一次请求怎样拿到文件内容？

## 看同一次工具调用留下的记录

[模型适配器](../src/stone_agent/providers/deepseek.py) 将返回内容解析为文本块和工具调用块。[循环](../src/stone_agent/core/loop.py) 保存 assistant 消息，再把工具调用交给 [ToolRegistry](../src/stone_agent/tools/registry.py)。[SessionLog](../src/stone_agent/session/log.py) 负责从事件中提取模型历史。

| 会话事件 | 用途 | 下一次请求中的形式 |
| --- | --- | --- |
| `step/start` | 定位这一步的 Turn 和 Step | 不直接发送 |
| `step/input-committed` | 一次提交领取 ID 和准入消息 | 每条准入消息对应一个 `role: user` |
| `assistant/message` | 记录模型的决定 | `role: assistant`，可包含多个 `tool_calls` |
| `tool/call` | 记录工具名和参数，便于跟踪 | 不单独增加消息 |
| `tool/result` | 记录成功结果或错误 | `role: tool`，用 `tool_call_id` 对应调用 |
| `step/end` | 标记这一步结束 | 不直接发送 |

下面是一次请求末尾的两条消息示意，省略前面的系统提示、用户问题和其他历史。

```json
[
  {
    "role": "assistant",
    "content": null,
    "tool_calls": [
      {
        "id": "call_1",
        "type": "function",
        "function": {"name": "list_files", "arguments": "{\"path\": \".\"}"}
      }
    ]
  },
  {"role": "tool", "tool_call_id": "call_1", "content": "inbox.py\nloop.py\nrunner.py"}
]
```

`SessionLog.append()` 每次写入事件时，同步把模型可见的消息或工具结果追加到历史列表。重试产生的 `assistant/attempt` 只留在日志中。循环将 `session.derive_messages()` 返回的列表副本交给 [freeze_request()](../src/stone_agent/context/builder.py) 构建请求快照，后续追加事件不会改变已发出的请求，也省去了逐步重扫全部事件的开销。

适配器把历史转换为 API 所需的 `messages`。可调用工具的定义在请求的 `tools` 中。Inbox 的队列、领取状态和 `user-4` 这样的本地消息 ID 都不会作为消息字段发送。

## 同一步中可以调用几个工具

模型一次可以提出多个调用。当前[执行器](../src/stone_agent/tools/executor.py)按顺序逐个执行，结果逐条写入 Session。只要有普通工具结果需要模型处理，下一步即使领取为空，也可以构建新的请求。工具显式声明 `concludes_turn` 时，循环可以直接进入收尾检查。

工具还可以通过 `additional_contexts` 追加补充输入，这部分才经过 `next_step`。默认的 `pre_step` 会附加运行环境消息，因此模型收到的输入可能比收件箱里领取的消息多。

## 动手验证

[工作区工具](../src/stone_agent/tools/workspace.py) 提供 `list_files`、`file_info`、`read_file`、`read_lines` 和 `search_text`。选定 `src/stone_agent` 后，尝试让模型读取一个不存在的文件，再让它列出当前目录。检查 `tool/result` 的 `is_error` 和下一次请求的 `tool_call_id`，观察错误如何成为下一步的输入。

---

[返回首页](../README.zh-CN.md) · [上一章](03-inbox.md) · [下一章](05-dialogue.md)
