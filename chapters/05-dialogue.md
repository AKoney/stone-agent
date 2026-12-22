# 05 · 记录一次对话

用[对话模板](../examples/template.py)向同一个 Agent 依次提问。运行前按[第 01 章](01-getting-started.md)配置模型。以下命令调用真实模型，可能产生费用。

```bash
mkdir -p tmp
PYTHONPATH=src python3 examples/template.py --workspace src/stone_agent \
  --config deepseek.config.json \
  "读取 core/runner.py，解释 run_agent 的返回值。" \
  "根据刚才读到的代码，解释为什么要先记下事件数量。" \
  > tmp/dialogue.jsonl
```

可替换、增加或减少问题。每轮完成后，脚本都会输出一行 JSON。未指定配置文件时，命令行示例使用环境变量 `DEEPSEEK_API_KEY`。重复执行前请更换输出文件名，以便保留上一次的记录。

| 字段 | 观察重点 |
| --- | --- |
| `turn` | 这一轮在会话中的编号 |
| `dialogue` | 本轮的用户输入和助手可见回复 |
| `tools` | 每次工具调用的步骤、名称、调用 ID 和错误标记 |
| `reason` | 轮次结束原因，例如 `completed`、`blocked` 或 `max-tokens` |

比较前后两次回答。追问时，模型是否再次读取了文件？如果这一轮的 `tools` 为空，模型仍可能从之前的[会话历史](04-session-tools.md)获得文件内容。

模板只导出对话和工具摘要。模型回复仍可能引用工作区的文件内容，学习记录请保存在本地 `tmp/`。

---

[返回首页](../README.zh-CN.md) · [上一章](04-session-tools.md) · [下一章](06-references.md)
