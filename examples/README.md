# StoneAgent 示例

## 通用对话模板

复制 [template.py](template.py) 即可开始自己的实验。`run_dialogue(agent, prompts)` 接收一个已创建的 Agent 和任意数量的问题。每次提交共用会话历史，返回一轮对话和工具执行摘要。

命令行示例使用 DeepSeek。在仓库根目录设置 `DEEPSEEK_API_KEY`，或添加 `--config deepseek.config.json`。每个带引号的参数是一条输入。

```bash
PYTHONPATH=src python3 examples/template.py --workspace src/stone_agent \
  "找出命令行入口" "它怎样启动 Agent？"
```

模型会收到工具读取的内容，在线调用可能产生费用。只选择允许分享的目录。命令逐轮输出 JSON，保存和解读记录见[对话记录](../chapters/05-dialogue.md)。

## 离线示例

以下示例使用预设响应和模拟文件，无需 API Key。完成[可编辑安装](../chapters/01-getting-started.md)后可以省略 `PYTHONPATH=src`。

| 示例 | 命令 | 观察重点 |
| --- | --- | --- |
| [最小单轮](run_agent.py) | `PYTHONPATH=src python3 examples/run_agent.py` | 一次提交、两次领取和最终回答 |
| [循环与拒绝](scripted_loop.py) | `PYTHONPATH=src python3 examples/scripted_loop.py` | 两条排队消息如何分轮处理，以及拒绝发生在哪一步 |
