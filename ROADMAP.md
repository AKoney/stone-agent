# StoneAgent 发展路线

[中文首页](README.zh-CN.md) · [English](README.md) · [开源项目对照](chapters/06-references.md)

**下一步建议先做会话回放。** 第一个目标是给定同一份事件记录，创建一个新的 Agent，在不调用模型、不执行工具的情况下，还原模型历史、待处理输入和下一轮编号。做到这一点后，再让用户关掉进程、重新打开并接着工作。

## 建议的发展路线

绿色表示已有核心基础，黄色表示下一步的开发重点。其余阶段按能力之间的依赖排列。

```mermaid
flowchart TD
    A["阶段一 · 核心循环<br/>Agent Loop / Inbox / Hooks"]
    B["阶段二 · 会话系统<br/>Session / Replay / Persistence"]
    C["阶段三 · 执行可靠性<br/>Retry / Cancel / Guard"]
    D["阶段四 · 上下文工程<br/>Context / Token / Compaction"]
    E["阶段五 · 工具与权限<br/>Tools / Shell / Sandbox"]
    F["阶段六 · 扩展系统<br/>Plugins / Skills / MCP"]
    G["阶段七 · 长期任务<br/>Plan / Goal / Jobs"]
    H["阶段八 · 多智能体协作<br/>Subagent / Team / Workflow"]

    A --> B --> C --> D --> E --> F --> G --> H

    style A fill:#d1fae5,stroke:#059669,color:#064e3b
    style B fill:#fef3c7,stroke:#d97706,color:#78350f
```

## 我们还缺什么？

对照 [StoneAgent `53928d0`](https://github.com/AKoney/stone-agent/tree/53928d0) 与 [DeepSeek Harness `da0d984`](https://github.com/deepseek-ai/deepseek-harness/tree/da0d9842537f4ce472691d53ad9467eaa5a0b0a8)。第一列链接到参考实现，第二列说明 StoneAgent 的进度。

🟢 核心机制已实现　🟡 已有部分能力　⚪ 待实现

| 模块 | StoneAgent 当前状态 | 还需补齐的能力 |
| --- | --- | --- |
| [Agent Loop](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/core/agent-loop/src/agent.ts) · [Guard](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/guard/README.zh.md) | 🟢 [同步循环](src/stone_agent/loop.py)支持多轮、多步和取消检查 | 对外提供停止入口，限制单轮步数，检测重复调用 |
| [Inbox](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/core/agent-loop/src/inbox.ts) | 🟢 [队列](src/stone_agent/inbox.py)支持领取、确认和退回 | 记录队列变化，回放待处理输入与领取状态 |
| [Hooks](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/core/README.zh.md) | 🟢 [串行与瀑布式 Hook](src/stone_agent/hooks.py) | 按作用域注册和卸载扩展，管理插件生命周期 |
| [Session](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/core/session-store/README.zh.md) · [Persistence](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/session/README.zh.md) | 🟡 [内存日志](src/stone_agent/messages.py)可生成模型历史 | 会话 ID、格式校验、持久化、恢复与分支 |
| [Checkpoint](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/session/session-checkpoint-policy/src/index.ts) · [Recovery](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/core/session/src/repair.ts) | ⚪ 待实现 | 保存关键执行边界，区分未启动与结果未知的工具，修复未结束的步骤 |
| [LLM](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/llm/README.zh.md) | 🟡 [模型接口](src/stone_agent/model.py)、流式和非流式响应、错误 Hook | 错误分类、有限重试、退避、Token 计量和更多模型适配器 |
| [System Prompt](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/core/system-prompt/README.zh.md) | 🟡 固定系统指令 | 分段组装提示词，按工作区加载指令 |
| [Context](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/context/README.zh.md) | 🟡 运行时消息与完整历史 | 按需引用文件，分配上下文预算 |
| [Compaction](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/compaction/README.zh.md) | ⚪ 待实现 | 压缩早期历史，裁剪过长的工具输出 |
| [Tools](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/core/tools/README.zh.md) | 🟡 [串行工具执行](src/stone_agent/tools.py)与五个只读文件工具 | 统一参数校验、超时控制、只读并发和受控写入 |
| [Permissions](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/interaction/README.zh.md) | ⚪ 待实现 | 按操作决定允许、拒绝或请求用户批准 |
| [Shell](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/shell/README.zh.md) · [Sandbox](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/sandbox/README.zh.md) | ⚪ 待实现 | 隔离命令执行环境，限制进程可访问的资源 |
| [Skills](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/skill/README.zh.md) | ⚪ 待实现 | 发现技能、按需加载、限定可见范围 |
| [MCP](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/mcp/README.zh.md) | ⚪ 待实现 | 连接外部服务，将工具接入权限和日志系统 |
| [Plan](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/plan/README.zh.md) · [Goal](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/goal/README.zh.md) | ⚪ 待实现 | 分解任务，跨轮次跟踪目标与完成条件 |
| [Jobs](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/jobs/README.zh.md) | ⚪ 待实现 | 后台执行、进度查询、取消与完成通知 |
| [Subagent](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/subagent/README.zh.md) | ⚪ 待实现 | 委派任务、隔离子会话、回传结果 |
| [Team](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/team/README.zh.md) · [Workflow](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/workflow/README.zh.md) | ⚪ 待实现 | 共享任务归属、管理依赖、编排多 Agent 协作 |
| [会话查询与交互](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/session-query/README.zh.md) | 🟡 [命令行](src/stone_agent/cli.py)和[本地网页](src/stone_agent/web.py)共用执行入口 | 展示工具进度，支持暂停、审批、历史查找与恢复 |

## 阶段二 · 会话系统

### 为什么先做回放

在当前实现中，给 `pre_step` 注册一个拒绝输入的 Hook，然后分别运行下面两种情况。

| 提交顺序 | 会话记录 | 停止后等待处理的消息 |
| --- | --- | --- |
| 提交 A，拒绝 A | `turn/start → turn/end(blocked)` | 空 |
| 提交 A 和 B，拒绝 A | `turn/start → turn/end(blocked)` | B |

两次运行的日志完全相同。即使把日志逐行写进文件，也无法判断重启后是否应该处理 B。原因在于 [Inbox](src/stone_agent/inbox.py) 独立维护队列，[SessionLog](src/stone_agent/messages.py) 只有在输入获准进入模型请求后才记录用户消息。

DeepSeek Harness 将队列的变化写入会话，再根据事件顺序恢复队列和领取状态。StoneAgent 可以先借用这个设计，让内存中的回放结果与实际运行一致。[队列投影源码](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/core/agent-loop/src/inbox.ts#L93-L119)

### 交付顺序

建议按以下顺序交付。每一步都可以独立演示。

1. **内存回放。** 记录输入进入和离开队列的事件，保留消息 ID、来源、顺序和目标队列。让实时执行和回放共用同一套状态更新逻辑。先覆盖已结束的轮次，确保重放后 B 只出现一次，已拒绝的 A 不会重新入队，下一轮和消息 ID 继续递增。
2. **跨进程续聊。** 为每个会话分配稳定 ID，用带版本的 JSONL 保存事件，校验序号和会话归属。先支持从完整轮次恢复。命令行重启后可以选回原会话，追问前一次读取的文件。恢复时重新取得凭据，避免把 API Key 写入日志。
3. **中断恢复。** 把检查点放到模型请求和工具执行的关键边界。进程在确认领取前退出时，归还尚未确认的输入；在步骤已开始、用户消息尚未写入时，保留足够信息判断输入去向。两个工具只返回一个结果时，保留已有结果，明确标注另一个调用的状态。对可能产生副作用且结果未知的操作，先核对外部状态。
4. **统一入口。** 命令行与网页使用同一套会话列表、恢复逻辑和进度事件。用户能看到上次停在哪一步，并决定是否继续。

[五轮实验](examples/five_turn_dialogue.py) 的导出文件会处理模型推理字段，并在实验结束后一次性写出。它适合教学分析。用于恢复的会话记录需要在执行期间增量保存，明确哪些信息可供下一次请求使用。

## 后续阶段的交付目标

| 阶段 | 可观察的交付结果 | 依赖 |
| --- | --- | --- |
| 三 · 执行可靠性 | 重复调用触发提醒或停止。取消后停止发起新请求，临时网络错误只在预算内重试。 | 步骤边界与可跟踪的调用状态 |
| 四 · 上下文工程 | 压缩早期历史后，模型仍能看到任务目标、近期决定和成对的工具调用与结果，用户仍可查阅原始记录。 | 模型用量估算与可回放的历史 |
| 五 · 工具与权限 | 用户能预览文件变更并批准或拒绝。被拒绝的操作不会写入文件，执行记录保留决定。 | 参数校验、权限策略、检查点与中断处理 |
| 六 · 扩展系统 | 新增 Skill 或 MCP 工具时，可以声明资源访问范围，接入现有审批与日志，并支持卸载。 | 稳定的工具接口与权限边界 |
| 七 · 长期任务 | 用户能查看目标、已完成步骤和后台任务状态，重启后可从保存的进度继续。 | 可恢复的会话、任务标识和检查点 |
| 八 · 多智能体协作 | 父任务能分派独立工作，追踪子任务进度，取消其中一项并汇总其余结果。 | 任务归属、会话隔离与结果回传 |

工具并发可以先从互不依赖的只读调用开始。多个 Agent 会同时引入多份历史、多个执行者和跨会话结果归属问题，因此把它安排在单 Agent 能可靠恢复之后。
