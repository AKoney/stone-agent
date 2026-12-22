# StoneAgent 开发指南

从一个能复现的问题开始。修改循环时，先写出预期的事件顺序，再用固定响应验证它。需要观察模型决策时，再运行在线实验。

## 开发环境

在仓库根目录选择一个 Python 3.10+ 环境。已有 Conda 环境时，直接激活它，例如 `conda activate superenv`。也可以新建虚拟环境。

```bash
python3 -m venv .venv
source .venv/bin/activate
```

在选好的环境中做一次可编辑安装，让测试、示例和编辑器都能从 `src/stone_agent` 导入当前源码。编辑器也要选择同一个 Python 解释器。

```bash
python -m pip install -e .
python -m examples.run_agent
python -m unittest discover -s tests -v
```

没有安装构建工具时，也可以直接在仓库根目录运行 `PYTHONPATH=src python3 -m unittest discover -s tests -v`。测试使用标准库和预设响应，不需要 API Key。

## 文件放在哪里

| 目录 | 用途 |
| --- | --- |
| [src/stone_agent/](src/stone_agent/) | 可安装的运行时代码、命令行与网页资源 |
| [examples/](examples/) | 通用对话模板和可独立运行的离线示例 |
| [chapters/](chapters/) | 每章回答一个问题，链接对应代码和验证方法 |
| [tests/](tests/) | 验证消息顺序、工具结果和运行边界的回归测试 |
| `tmp/` | 本地实验、临时测试、讲义和运行记录，按需创建，Git 忽略 |
| [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) | 第三方材料的来源与许可原文 |

## 运行时代码导航

从 [core/runner.py](src/stone_agent/core/runner.py) 的 `run_agent()` 开始。它提交一条输入，调用循环，再把这次新增的事件交给调用方。CLI、网页和 Python 调用方共用这条路径。

| 子包 | 当前职责 | 代码入口 |
| --- | --- | --- |
| `core` | 轮次、步骤、输入领取、生命周期与取消 | [循环](src/stone_agent/core/loop.py) · [生命周期](src/stone_agent/core/lifecycle.py) |
| `session` | 事件编解码、历史与队列投影、JSONL 存储和恢复 | [日志](src/stone_agent/session/log.py) · [投影](src/stone_agent/session/projection.py) · [恢复](src/stone_agent/session/repair.py) |
| `providers` | 统一请求和流式响应，提供离线脚本模型和 DeepSeek 适配器 | [协议](src/stone_agent/providers/base.py) · [离线模型](src/stone_agent/providers/scripted.py) |
| `context` | 组装指令、工具定义、运行环境与历史快照 | [请求构建](src/stone_agent/context/builder.py) |
| `tools` | 工具定义、注册、串行调度与只读工作区工具 | [注册表](src/stone_agent/tools/registry.py) · [执行器](src/stone_agent/tools/executor.py) |
| `policies` | 步数上限、重复调用检测、错误分类、退避重试和工作区路径限制 | [执行限制](src/stone_agent/policies/guard.py) · [重试](src/stone_agent/policies/retry.py) · [路径](src/stone_agent/policies/permission.py) |
| `sandbox` | 定义受限命令的输入、结果和执行器协议 | [执行接口](src/stone_agent/sandbox/executor.py) |
| `extensions` | 串行与瀑布式 Hook | [Hook](src/stone_agent/extensions/hooks.py) |
| `interfaces` | 创建 Agent、恢复会话、展示对话与维护入口生命周期 | [共享装配](src/stone_agent/interfaces/interaction.py) · [CLI](src/stone_agent/interfaces/cli.py) · [Web](src/stone_agent/interfaces/web/server.py) |

**预留能力**　OpenAI 适配器、Skills 和 MCP 目前只保留模块位置。Token 计量、上下文压缩和沙箱执行只定义了接口。默认工作区仍只提供读取与搜索，不会执行 Shell 命令。

### 导入与依赖

新代码直接使用子包。原有的 `stone_agent.loop`、`stone_agent.model`、`stone_agent.storage` 等路径保留兼容导出。消息类型仍由 [messages.py](src/stone_agent/messages.py) 提供。

```python
from stone_agent.core import AgentLoop, run_agent
from stone_agent.messages import TextBlock
from stone_agent.providers import Finish, ScriptedModel, StreamChunk
from stone_agent.session import SessionLog
from stone_agent.tools import ToolRegistry

model = ScriptedModel(script=[
    [StreamChunk(block=TextBlock("ok")), StreamChunk(finish=Finish("stop"))],
])
agent = AgentLoop(model, ToolRegistry())
run_agent(agent, "hello")
restored = SessionLog.from_jsonl(agent.session.to_jsonl())
assert restored.derive_messages() == agent.session.derive_messages()
```

接入新模型时实现 `LanguageModel`，在入口选择适配器。循环只使用统一协议。修改事件格式时同时检查编解码、投影、旧日志和中断恢复。单独导入 `stone_agent.session` 可以离线回放，无需初始化模型、工具或界面。

## 执行策略

每个 Step 独立计算重试次数。默认首次请求失败后最多再试 3 次，依次等待 0.5、1、2 秒。网络超时、连接中断和 HTTP 408、429、500、502、503、504 会触发退避。服务端若返回 `Retry-After`，按两种等待时间中较长的一个执行。服务端要求等待超过 30 秒时，当前请求直接失败。

认证、权限、余额、参数和响应格式错误直接终止。未分类的错误默认停止，旧适配器可通过 `request_error` Hook 明确批准重试。Hook 可以拒绝临时错误的重试，无法突破次数限制或放行已知的永久错误。退避期间可取消。网络中断后服务端可能已处理上次请求，重试可能产生额外用量。

同一轮连续 3 步的工具批次完全相同时，循环记录 `guard/stop` 并以 `blocked` 收尾。比较工具顺序、名称、执行时的参数、错误标记和输出，忽略调用 ID 和 JSON 对象键顺序。分页参数、结果或待处理的下一步输入发生变化时，重新计数。已执行的结果仍可回放。这个检查在批次结束后进行，不能替代写操作的幂等保护。

Python 调用方可以在 `AgentLoop(...)` 或 `AgentLoop.from_session(...)` 中覆盖默认值。下面的离线示例模拟第一次请求超时，等待一秒后重试成功。

```python
from stone_agent.core import AgentLoop, run_agent
from stone_agent.messages import TextBlock
from stone_agent.policies.retry import RetryPolicy
from stone_agent.providers import Finish, ScriptedModel, StreamChunk
from stone_agent.tools import ToolRegistry

model = ScriptedModel(script=[
    [StreamChunk(finish=Finish("error", error_kind="timeout"))],
    [StreamChunk(block=TextBlock("ok")), StreamChunk(finish=Finish("stop"))],
])
agent = AgentLoop(
    model, ToolRegistry(),
    max_retries=2,
    retry_policy=RetryPolicy(initial_delay=1, max_delay=10),
    repeat_limit=4,
)
events = run_agent(agent, "hello")
assert [e.data["delay_seconds"] for e in events if e.type == "assistant/retry"] == [1]
assert events[-1].data["reason"] == "completed"
```

`max_retries=0` 禁止重试，`repeat_limit=None` 关闭重复检测。两个选项都保留每轮步数上限。离线验证见[策略测试](tests/test_policies.py)。

## 提交前检查

- 运行测试和受影响的示例。修改网页时，用 `./execute` 启动本地服务并检查页面。
- 用户可见行为改变时，更新对应章节。新增章节时，检查前后章导航。
- 说明改动解决的问题、如何复现和验证。真实模型输出可能变化，优先断言角色、事件顺序和调用 ID。
- 使用 `git diff --check` 检查格式，并用 `git status --short` 确认不包含私有配置、密钥或原始对话。
