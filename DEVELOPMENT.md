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
stone-agent --help
python -m unittest discover -s tests -v
```

没有安装构建工具时，也可以直接在仓库根目录运行 `PYTHONPATH=src python3 -m unittest discover -s tests -v`。测试使用标准库和预设响应，不需要 API Key。

## 快速上手

安装后用 `stone-agent` 启动交互式命令行，也可以运行 `python -m stone_agent`。下面的命令把可读取范围限定为仓库里的 `src` 目录。若未设置密钥，终端会提示输入并隐藏内容。

```bash
stone-agent --workspace ./src --show-usage
```

要在 Python 中接入，参考根目录的 [quickstart.py](quickstart.py)。脚本调用 `create_agent` 绑定模型和只读工具，再由 `run_agent` 处理一个问题。它使用内存会话，回答写到标准输出，最近一步的 Token 用量写到标准错误。

在 macOS 的 zsh 中可以这样设置当前终端的密钥并运行脚本。已设置 `DEEPSEEK_API_KEY` 时跳过前两行。

```zsh
read -rs "DEEPSEEK_API_KEY?API Key: "
export DEEPSEEK_API_KEY
python quickstart.py --workspace ./src "请概括这个包的目录结构"
```

省略问题时，脚本从终端或管道读取输入。要自定义 API 地址、模型、思考模式或上下文预算，复制[配置模板](deepseek.config.example.json)到本地 `deepseek.config.json`，修改后显式传入路径。已有本地配置时可直接使用。

```bash
python quickstart.py --config deepseek.config.json --workspace ./src "模型请求在哪里构建？"
stone-agent --config deepseek.config.json --workspace ./src --show-usage
```

环境变量优先于文件中的 `api_key`。只使用可信的配置和 API 地址。模型可以通过工具读取工作区文件，工具结果会发送到模型服务。请选择不包含私钥、凭据和私密数据的目录。命令行和 `./execute` 启动的本地网页会将会话保存到 `~/.stone-agent/sessions`。

## 文件放在哪里

| 目录 | 用途 |
| --- | --- |
| [src/stone_agent/](src/stone_agent/) | 可安装的运行时代码、命令行与网页资源 |
| [quickstart.py](quickstart.py) | 最小接入示例，接受 API 配置、输入和工作区 |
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
| `context` | 构建请求、输入计量、预算检查和历史压缩 | [请求构建](src/stone_agent/context/builder.py) · [计量](src/stone_agent/context/token_meter.py) · [预算](src/stone_agent/context/budget.py) · [压缩](src/stone_agent/context/compaction.py) |
| `tools` | 工具定义、注册、串行调度与只读工作区工具 | [注册表](src/stone_agent/tools/registry.py) · [执行器](src/stone_agent/tools/executor.py) |
| `policies` | 步数上限、重复调用检测、错误分类、退避重试和工作区路径限制 | [执行限制](src/stone_agent/policies/guard.py) · [重试](src/stone_agent/policies/retry.py) · [路径](src/stone_agent/policies/permission.py) |
| `sandbox` | 定义受限命令的输入、结果和执行器协议 | [执行接口](src/stone_agent/sandbox/executor.py) |
| `extensions` | 串行与瀑布式 Hook | [Hook](src/stone_agent/extensions/hooks.py) |
| `interfaces` | 创建 Agent、恢复会话、展示对话与维护入口生命周期 | [共享装配](src/stone_agent/interfaces/interaction.py) · [CLI](src/stone_agent/interfaces/cli.py) · [Web](src/stone_agent/interfaces/web/server.py) |

**预留能力**　OpenAI 适配器、Skills 和 MCP 目前只保留模块位置。沙箱执行只定义了接口。默认工作区仍只提供读取与搜索，不会执行 Shell 命令。

### 导入与依赖

从功能所属的子包导入。包顶层只保留初始化、模块入口、[消息类型](src/stone_agent/messages.py)和[配置](src/stone_agent/config.py)。会话持久化使用 `from stone_agent.session.storage import JsonlSessionStore`，通过 `create()`、`open()` 和 `snapshot()` 分别创建、续写和只读查看会话。写入结束后调用 `session.close()`。

命令行入口是 `stone_agent.interfaces.cli`。运行 `python -m stone_agent.interfaces.web` 可启动网页，[静态资源](src/stone_agent/interfaces/web/assets/)随该子包一起安装。切换源码版本后请在当前环境重新运行 `python -m pip install -e .` 更新命令入口。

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

接入新模型时实现 `LanguageModel`，在入口选择适配器。循环只使用统一协议。修改事件格式时同时检查编解码、投影和中断恢复。单独导入 `stone_agent.session` 可以离线回放，无需初始化模型、工具或界面。

会话文件只支持 JSONL v2。首行为 `session/header`，已接纳的输入通过 `step/input-committed` 整批提交。文件头版本不符或包含逐条提交的输入时，列表跳过该文件，显式打开会报告错误。读取与恢复不会自动迁移文件。

## Token 计量和上下文预算

**可用输入 = 窗口容量 − 预留输出 − 安全余量。** [官方 DeepSeek 模型](https://api-docs.deepseek.com/quick_start/pricing)按 1,000,000 token 窗口计算。StoneAgent 默认预留 32,768 给输出，另留 4,096 作为估算余量，可用输入为 963,136。适配器会把预留输出作为请求的 `max_tokens`。自定义地址或未知模型没有默认窗口，未配置时只计量。

| 配置项 | 约束 |
| --- | --- |
| `context_budget.window` | 正整数，按实际模型窗口填写 |
| `context_budget.reserved_output` | 正整数，不能超过服务支持的输出上限 |
| `context_budget.safety_margin` | 非负整数，省略时为 0。扣除两项预留后至少要有 1 个输入 token |

每个 Step 在提交输入前记录一次 `context/estimate`。默认计量器把指令、工具定义和全部可见消息编码为紧凑 JSON，按每 3 个 UTF-8 字节约 1 token 向上取整。它会计入工具调用、参数、返回值和回传的推理内容。模型分词方式各异，估算可能偏高或偏低。服务端返回的[用量](https://api-docs.deepseek.com/quick_start/token_usage)单独记为 `context/usage`，按请求尝试标记。缺少用量的响应无法用于精确计费统计。

### 上下文压缩

输入等于预算上限时原样发送。超过上限时，[压缩器](src/stone_agent/context/compaction.py)在本地生成候选请求，沿用当前计量器重新检查。没有配置窗口时只计量。

1. 保留系统指令、工具定义、首条和最近一次用户输入所在的批次、最近一条独立文本答复、最近一批工具调用和本步新输入。未被模型消费的工具输出保留全文。
2. 已有后续答复的工具输出超过 640 个字符时，先保留首尾各 256 个字符，标记来源事件。仍超限时，从早到晚按组替换历史。同一批工具调用和对应结果一起处理，配对不完整时停止压缩。
3. 每个被替换的连续区间保留最后三段对话的短摘录、工具调用次数和来源事件范围。摘录仍过长时只留下来源提示。该策略按位置选择内容，可能遗漏较早的决定。它不调用额外模型，也不把工具原文或隐藏推理写入摘录。

`context/compaction` 记录前后估算值、来源区间和缩短的工具结果序号。`context/estimate` 记录最终请求的估算值。同一步的重试沿用相同快照。下一步从会话原文重新构建，日志和对话展示始终保留原文。命令行加 `--show-usage` 或在网页顶部查看最近一步的用量。见[长会话回归测试](tests/test_compaction.py)。

重新计量仍超限时，`ContextBudgetExceeded` 会报告还需减少的 Token 数，本步不会发出请求。未提交的输入退回队列。命令行可用 `stone-agent --list-sessions` 找到会话，调整配置后用 `stone-agent --resume SESSION_ID --config deepseek.config.json` 恢复，有待处理输入时使用 `/continue`。如果已提交的历史本身过长，需使用更大窗口的模型或新建会话。

Python 调用方可将 `context_budget=ContextBudget(window=8192, reserved_output=1024, safety_margin=256)` 交给 `AgentLoop` 或 `AgentLoop.from_session`。从 `stone_agent.context.budget` 导入 `ContextBudget`。需要特定模型的分词器时，通过 `token_meter=` 注入实现 `count_input(request)` 的对象。见[预算边界测试](tests/test_context.py)。

## 执行策略

每个 Step 独立计算重试次数。默认首次请求失败后最多再试 3 次，依次等待 0.5、1、2 秒。网络超时、连接中断和 HTTP 408、429、500、502、503、504 会触发退避。服务端若返回 `Retry-After`，按两种等待时间中较长的一个执行。服务端要求等待超过 30 秒时，当前请求直接失败。

认证、权限、余额、参数和响应格式错误直接终止。未分类的错误默认停止，适配器可通过 `request_error` Hook 明确批准重试。Hook 可以拒绝临时错误的重试，无法突破次数限制或放行已知的永久错误。退避期间可取消。网络中断后服务端可能已处理上次请求，重试可能产生额外用量。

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
- 用户可见行为改变时，核对快速上手脚本、配置模板和开发指南。
- 说明改动解决的问题、如何复现和验证。真实模型输出可能变化，优先断言角色、事件顺序和调用 ID。
- 使用 `git diff --check` 检查格式，并用 `git status --short` 确认不包含私有配置、密钥或原始对话。
