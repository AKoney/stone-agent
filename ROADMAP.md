# StoneAgent 发展路线

[中文首页](README.zh-CN.md) · [English](README.md) · [开发指南](DEVELOPMENT.md)

**下一步聚焦工具权限。** 运行时已支持按预算压缩早期历史，保留原始会话和工具配对。下一阶段先让用户能预览、批准或拒绝一次文件变更，并在执行前核对目标文件是否发生变化。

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
    style B fill:#d1fae5,stroke:#059669,color:#064e3b
    style C fill:#d1fae5,stroke:#059669,color:#064e3b
    style D fill:#d1fae5,stroke:#059669,color:#064e3b
    style E fill:#fef3c7,stroke:#d97706,color:#78350f
```

## 我们还缺什么？

对照 [StoneAgent 当前实现](src/stone_agent/) 与 [DeepSeek Harness `da0d984`](https://github.com/deepseek-ai/deepseek-harness/tree/da0d9842537f4ce472691d53ad9467eaa5a0b0a8)。第一列链接到参考实现，第二列说明 StoneAgent 的进度。

🟢 核心机制已实现　🟡 已有部分能力　⚪ 待实现

| 模块 | StoneAgent 当前状态 | 还需补齐的能力 |
| --- | --- | --- |
| [Agent Loop](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/core/agent-loop/src/agent.ts) · [Guard](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/guard/README.zh.md) | 🟢 [同步循环](src/stone_agent/core/loop.py)支持取消和[连续重复检测](src/stone_agent/policies/guard.py) | 评估交替循环与长任务中的进展判断 |
| [Inbox](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/core/agent-loop/src/inbox.ts) | 🟢 [队列](src/stone_agent/core/inbox.py)支持领取、确认和退回 | 在界面展示待处理输入与领取状态 |
| [Hooks](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/core/README.zh.md) | 🟢 [串行与瀑布式 Hook](src/stone_agent/extensions/hooks.py) | 按作用域注册和卸载扩展，管理插件生命周期 |
| [Session](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/core/session-store/README.zh.md) · [Persistence](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/session/README.zh.md) | 🟢 [会话日志](src/stone_agent/session/log.py)支持回放，[JSONL 存储](src/stone_agent/session/storage.py)支持独占续写与只读快照 | 会话分支与长日志的加载优化 |
| [Checkpoint](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/session/session-checkpoint-policy/src/index.ts) · [Recovery](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/core/session/src/repair.ts) | 🟡 [中断恢复](src/stone_agent/session/repair.py)可归还输入并补齐未结束的工具结果 | 为有副作用的操作增加核对和检查点 |
| [LLM](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/llm/README.zh.md) | 🟡 [模型接口](src/stone_agent/providers/base.py)、流式和非流式响应、错误 Hook 和[可取消的退避重试](src/stone_agent/policies/retry.py) | 更多模型适配器和专用分词器 |
| [System Prompt](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/core/system-prompt/README.zh.md) | 🟡 固定系统指令 | 分段组装提示词，按工作区加载指令 |
| [Context](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/context/README.zh.md) | 🟡 [请求构建](src/stone_agent/context/builder.py)、[输入计量](src/stone_agent/context/token_meter.py)和[预算检查](src/stone_agent/context/budget.py) | 按需引用文件、校准不同模型的估算误差 |
| [Compaction](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/compaction/README.zh.md) | 🟡 [本地摘录与工具输出裁剪](src/stone_agent/context/compaction.py)，压缩后重新计量，[原始会话可回放](tests/test_compaction.py) | 跟踪跨轮目标变更，评估摘要的事实保留率 |
| [Tools](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/core/tools/README.zh.md) | 🟡 [串行工具执行](src/stone_agent/tools/executor.py)与五个只读文件工具 | 统一参数校验、超时控制、只读并发和受控写入 |
| [Permissions](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/interaction/README.zh.md) | 🟡 [工作区路径限制](src/stone_agent/policies/permission.py) | 按操作决定允许、拒绝或请求用户批准 |
| [Shell](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/shell/README.zh.md) · [Sandbox](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/sandbox/README.zh.md) | ⚪ 待实现 | 隔离命令执行环境，限制进程可访问的资源 |
| [Skills](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/skill/README.zh.md) | ⚪ 待实现 | 发现技能、按需加载、限定可见范围 |
| [MCP](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/mcp/README.zh.md) | ⚪ 待实现 | 连接外部服务，将工具接入权限和日志系统 |
| [Plan](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/plan/README.zh.md) · [Goal](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/goal/README.zh.md) | ⚪ 待实现 | 分解任务，跨轮次跟踪目标与完成条件 |
| [Jobs](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/jobs/README.zh.md) | ⚪ 待实现 | 后台执行、进度查询、取消与完成通知 |
| [Subagent](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/subagent/README.zh.md) | ⚪ 待实现 | 委派任务、隔离子会话、回传结果 |
| [Team](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/team/README.zh.md) · [Workflow](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/workflow/README.zh.md) | ⚪ 待实现 | 共享任务归属、管理依赖、编排多 Agent 协作 |
| [会话查询与交互](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/session-query/README.zh.md) | 🟡 [命令行](src/stone_agent/interfaces/cli.py)和[本地网页](src/stone_agent/interfaces/web/server.py)共用执行入口 | 展示工具进度，支持暂停、审批、历史查找与恢复 |

## 阶段二 · 会话系统

### 从事件恢复会话

给 `pre_step` 注册一个拒绝输入的 Hook。提交 A 和 B，拒绝 A 后重建会话，只有 B 应当留在队列中。[回放测试](tests/test_session_replay.py)验证了这一场景。

- [Inbox](src/stone_agent/core/inbox.py) 记录领取和退回。输入获准后，同一条事件提交原始领取 ID 和最终消息。[投影](src/stone_agent/session/projection.py) 用相同规则更新实时状态和回放状态。
- [存储层](src/stone_agent/session/storage.py) 校验格式版本、会话 ID 和事件序号。只读查看不会修复文件，可写恢复时同一会话只允许一个写入者。
- [恢复逻辑](src/stone_agent/session/repair.py) 区分工具未启动和执行结果未知。无法确认结果时保留核对提示，回放期间不会重发模型请求或工具调用。
- 命令行支持 `--list-sessions` 和 `--resume`。网页服务提供会话列表和恢复接口，页面上的历史查找和进度展示仍待完善。

## 阶段三及后续交付目标

| 阶段 | 可观察的交付结果 | 依赖 |
| --- | --- | --- |
| 三 · 执行可靠性 | 重复调用触发提醒或停止。取消后停止发起新请求，临时网络错误只在预算内重试。 | 步骤边界与可跟踪的调用状态 |
| 四 · 上下文工程 | 压缩早期历史后，模型仍能看到任务目标、近期决定和成对的工具调用与结果，用户仍可查阅原始记录。 | 模型用量估算与可回放的历史 |
| 五 · 工具与权限 | 用户能预览文件变更并批准或拒绝。被拒绝的操作不会写入文件，执行记录保留决定。 | 参数校验、权限策略、检查点与中断处理 |
| 六 · 扩展系统 | 新增 Skill 或 MCP 工具时，可以声明资源访问范围，接入现有审批与日志，并支持卸载。 | 稳定的工具接口与权限边界 |
| 七 · 长期任务 | 用户能查看目标、已完成步骤和后台任务状态，重启后可从保存的进度继续。 | 可恢复的会话、任务标识和检查点 |
| 八 · 多智能体协作 | 父任务能分派独立工作，追踪子任务进度，取消其中一项并汇总其余结果。 | 任务归属、会话隔离与结果回传 |

工具并发可以先从互不依赖的只读调用开始。多个 Agent 会同时引入多份历史、多个执行者和跨会话结果归属问题，因此把它安排在单 Agent 能可靠恢复之后。
