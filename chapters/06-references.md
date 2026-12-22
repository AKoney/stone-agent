# 06 · 开源项目对照

StoneAgent 是独立的 Python 学习项目。以下链接指向阅读时使用的源码版本，方便逐段对照。运行本项目无需安装这些仓库。

| 项目 | 参考关系 | 推荐对照内容 |
| --- | --- | --- |
| [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness) | 核心流程的主要设计参考 | [Turn 与 Step 循环](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/core/agent-loop/src/agent.ts#L315-L384)、[Inbox 领取与回退](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/core/agent-loop/src/inbox.ts)、[工具结果记录](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/core/tools/src/batch.ts#L236-L269) |
| [OpenAI Codex](https://github.com/openai/codex) | 运行时架构对照阅读 | 比较 Rust 实现中的 [run_turn](https://github.com/openai/codex/blob/50ee3c0e537f6b02f720cb90cfa6369841275239/codex-rs/core/src/session/turn.rs#L234) 与 [工具路由](https://github.com/openai/codex/blob/50ee3c0e537f6b02f720cb90cfa6369841275239/codex-rs/core/src/tools/router.rs) |
| [dsh-superagent-prototype](https://github.com/deepseek-ai/dsh-superagent-prototype) | 应用层研究案例 | 阅读[任务执行与恢复](https://github.com/deepseek-ai/dsh-superagent-prototype/blob/8c32a9dc5d72c033816c6a8110b37f40cf94fba4/docs/003-execution.md)，理解长期任务如何绑定执行会话和工作目录 |

对照两边的 `step/start`。DeepSeek Harness 通过 [Inbox 投影](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/core/agent-loop/src/inbox.ts#L105-L107)处理事件，清空待确认的领取记录。StoneAgent 在[请求准备完成后](../src/stone_agent/core/loop.py)写入 `step/input-committed`，由[会话投影](../src/stone_agent/session/projection.py)确认领取。给两处代码分别打断点，观察哪一步改变了 Inbox。

DeepSeek Harness 的版权及 MIT 许可声明见[第三方声明](../THIRD_PARTY_NOTICES.md)。

## 下一步研究

当前实现使用同步循环和串行工具执行，会话支持内存与本地 JSONL 两种方式。可以从下面三个问题中选择一个实验，每次只改变一个条件。

- **并发工具**。让两个工具以相反的顺序完成，检查结果能否通过 `tool_call_id` 正确配对。
- **状态恢复**。在领取消息后、确认前中断执行，比较保存队列快照和重放事件各需哪些信息。
- **调用中断**。模型已经请求两个工具，但只返回一个结果时，如何让下一次请求仍包含完整的调用与结果配对？

---

[返回首页](../README.zh-CN.md) · [上一章](05-dialogue.md) · [开发指南](../DEVELOPMENT.md)
