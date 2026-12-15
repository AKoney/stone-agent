# StoneAgent

StoneAgent 是一个持续演进的 **Python Agent 学习与研究项目**。我们从一个能运行的最小循环出发，对照开源实现，用代码和对话记录研究模型如何调用工具、利用历史消息、从错误中继续执行。

[阅读源码](src/stone_agent/runner.py) · [运行示例](examples/) · [参与开发](CONTRIBUTING.md)

## 快速开始

在仓库根目录使用 Python 3.10+ 启动本地网页。

```bash
./execute
```

打开终端显示的地址，填写 DeepSeek API Key 和工作区路径。建议先选 `src/stone_agent`，工具读取的文件内容可能随请求发送给模型。按 `Ctrl+C` 停止服务。

## 学习章节

| 章节 | 要回答的问题 |
| --- | --- |
| [01 · 运行与配置](chapters/01-getting-started.md) | 如何连接模型，或在本地复现一次执行？ |
| [02 · Agent Loop](chapters/02-agent-loop.md) | 从 `submit()` 开始，一轮对话为什么会执行多个 Step？ |
| [03 · Inbox 与 Hook](chapters/03-inbox.md) | 一条消息何时被领取、确认或退回？ |
| [04 · Session 与工具](chapters/04-session-tools.md) | 收件箱为空时，模型如何看到上一步的工具结果？ |
| [05 · 五轮对话实验](chapters/05-five-turns.md) | 怎样从请求记录重建一次路径纠错？ |
| [06 · 开源项目对照](chapters/06-references.md) | 如何对照 DeepSeek Harness、OpenAI Codex 和 dsh-superagent 阅读源码？ |
