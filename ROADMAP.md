# StoneAgent 发展路线

[中文首页](README.md) · [English](README.en.md) · [开源项目对照](chapters/06-references.md)

**下一步建议先做会话回放。** 第一个目标是给定同一份事件记录，创建一个新的 Agent，在不调用模型、不执行工具的情况下，还原模型历史、待处理输入和下一轮编号。做到这一点后，再让用户关掉进程、重新打开并接着工作。

## 为什么先做回放

在当前实现中，给 `pre_step` 注册一个拒绝输入的 Hook，然后分别运行下面两种情况。

| 提交顺序 | 会话记录 | 停止后等待处理的消息 |
| --- | --- | --- |
| 提交 A，拒绝 A | `turn/start → turn/end(blocked)` | 空 |
| 提交 A 和 B，拒绝 A | `turn/start → turn/end(blocked)` | B |

两次运行的日志完全相同。即使把日志逐行写进文件，也无法判断重启后是否应该处理 B。原因在于 [Inbox](src/stone_agent/inbox.py) 独立维护队列，[SessionLog](src/stone_agent/messages.py) 只有在输入获准进入模型请求后才记录用户消息。

DeepSeek Harness 将队列的变化写入会话，再根据事件顺序恢复队列和领取状态。StoneAgent 可以先借用这个设计，让内存中的回放结果与实际运行一致。[队列投影源码](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/core/agent-loop/src/inbox.ts#L93-L119)

## 模块对照

基线为 [StoneAgent `53928d0`](https://github.com/AKoney/stone-agent/tree/53928d0) 和 [DeepSeek Harness `da0d984`](https://github.com/deepseek-ai/deepseek-harness/tree/da0d9842537f4ce472691d53ad9467eaa5a0b0a8)。下表按能力组织，左栏链接指向该版本的参考实现。

| DeepSeek Harness | StoneAgent 已有基础 | 还需要补齐 |
| --- | --- | --- |
| [循环](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/core/agent-loop/src/agent.ts) · [运行保护](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/guard/README.zh.md) | [同步循环](src/stone_agent/loop.py)、轮次、步骤和取消检查 | 对外提供停止入口、限制单轮步数、检测重复调用、限制工具耗时 |
| [会话存储](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/core/session-store/README.zh.md) · [持久化](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/session/README.zh.md) | 内存事件和模型历史，五轮实验可导出记录 | 会话标识、事件格式与校验、队列回放、本地保存、恢复与分支 |
| [检查点](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/session/session-checkpoint-policy/src/index.ts) · [中断修复](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/core/session/src/repair.ts) | 按调用 ID 记录工具请求和结果 | 保存关键执行边界，区分未启动和结果未知的工具，修复未结束的步骤 |
| [模型服务](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/llm/README.zh.md) | [模型接口](src/stone_agent/model.py)、DeepSeek 流式与非流式响应、错误 Hook | 错误分类、有限重试、退避、用量计量与更多模型适配器 |
| [提示词](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/core/system-prompt/README.zh.md) · [上下文](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/context/README.zh.md) · [压缩](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/compaction/README.zh.md) | 固定系统指令、运行时消息和完整历史 | 工作区指令、按需引用文件、上下文预算、长输出裁剪和历史摘要 |
| [工具](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/core/tools/README.zh.md) · [审批](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/interaction/README.zh.md) · [沙箱](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/sandbox/README.zh.md) | [串行工具执行](src/stone_agent/tools.py)、执行前后 Hook、五个只读文件工具 | 统一参数校验、权限与审批、受限写入和命令执行、可安全并行的读操作 |
| [核心组件](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/core/README.zh.md) · [Skills](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/skill/README.zh.md) · [MCP](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/mcp/README.zh.md) | Python Hook 和工具注册表 | 组件注册与卸载、按会话限定工具可见性、按需发现和加载外部能力 |
| [目标](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/goal/README.zh.md) · [后台任务](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/jobs/README.zh.md) · [子 Agent](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/subagent/README.zh.md) | 单个 Agent 可连续处理多轮请求 | 可持续追踪的目标、任务归属与取消、子会话隔离、结果回传 |
| [交互](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/interaction/README.zh.md) · [会话查询](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/session-query/README.zh.md) | [命令行](src/stone_agent/cli.py)和[本地网页](src/stone_agent/web.py)共用执行入口 | 在执行中展示工具进度，支持暂停、审批、历史查找与恢复 |

## 第一个里程碑 · 可恢复的会话

建议按以下顺序交付。每一步都可以独立演示。

1. **内存回放。** 记录输入进入和离开队列的事件，保留消息 ID、来源、顺序和目标队列。让实时执行和回放共用同一套状态更新逻辑。先覆盖已结束的轮次，确保重放后 B 只出现一次，已拒绝的 A 不会重新入队，下一轮和消息 ID 继续递增。
2. **跨进程续聊。** 为每个会话分配稳定 ID，用带版本的 JSONL 保存事件，校验序号和会话归属。先支持从完整轮次恢复。命令行重启后可以选回原会话，追问前一次读取的文件。恢复时重新取得凭据，避免把 API Key 写入日志。
3. **中断恢复。** 把检查点放到模型请求和工具执行的关键边界。进程在确认领取前退出时，归还尚未确认的输入；在步骤已开始、用户消息尚未写入时，保留足够信息判断输入去向。两个工具只返回一个结果时，保留已有结果，明确标注另一个调用的状态。对可能产生副作用且结果未知的操作，先核对外部状态。
4. **统一入口。** 命令行与网页使用同一套会话列表、恢复逻辑和进度事件。用户能看到上次停在哪一步，并决定是否继续。

[五轮实验](examples/five_turn_dialogue.py) 的导出文件会处理模型推理字段，并在实验结束后一次性写出。它适合教学分析。用于恢复的会话记录需要在执行期间增量保存，明确哪些信息可供下一次请求使用。

## 后续顺序

| 阶段 | 可观察的交付结果 | 依赖 |
| --- | --- | --- |
| 执行控制 | 连续重复调用会触发提醒或停止；用户取消后，任务停止发起新请求；临时网络错误只在预算内重试。 | 步骤边界与可跟踪的调用状态 |
| 上下文管理 | 长对话可以压缩早期历史，保留任务目标、近期决定和成对的工具调用与结果；原始记录仍可查阅。 | 模型用量估算与可回放的历史 |
| 受控工具 | 用户能预览文件变更并批准或拒绝。被拒绝的操作不会写入文件，执行记录保留决定。 | 参数校验、权限策略、检查点与中断处理 |
| 可扩展能力 | 新增一个 Skill 或 MCP 工具时，声明它能访问的资源，接入现有审批与日志，并支持卸载。 | 稳定的工具接口与权限边界 |
| 长任务与协作 | 父任务能分派独立工作，追踪子任务进度，取消其中一项，并在重启后找回已完成的结果。 | 可恢复的会话、任务标识和隔离机制 |

工具并发可以先从互不依赖的只读调用开始。多个 Agent 会同时引入多份历史、多个执行者和跨会话结果归属问题，因此把它安排在单 Agent 能可靠恢复之后。
