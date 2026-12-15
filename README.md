# StoneAgent

**用 Python 研究一个 Agent 如何从收到消息，一步步走到完成任务。**

如果模型第一次读错了文件路径，谁决定再查一次目录？如果下一步的收件箱是空的，模型又从哪里看到了上一次的错误？

StoneAgent 是一个围绕 **Agent Runtime** 的学习与研究项目。它把模型请求、工具执行、消息队列和会话记录放在同一条可追踪的执行链上。你可以用 DeepSeek 运行真实对话，导出每一步的数据，再回到 Python 源码核对自己的理解。

[快速开始](#快速开始) · [跟读一次执行](#跟读一次执行) · [五轮对话实验](#五轮对话实验) · [源码阅读路线](#源码阅读路线) · [参考项目](#参考项目)

## 快速开始

使用 Python 3.10 或更高版本，运行时只依赖标准库。以下命令均在仓库根目录执行。在线对话需要 DeepSeek API Key，并可能产生费用。

### 终端对话

```bash
python3 -m stone_agent --workspace ./stone_agent
```

按提示输入密钥，终端不会回显。可以先问下面这个问题。

> 请用 file_info 和 read_file 检查 runner.py。解释 submit 和 run 的调用顺序，以及 run_agent 返回了什么。

指定的工作区已经是 `stone_agent/`，所以工具使用的相对路径是 `runner.py`。接着问「上一次读到的文件里，为什么要先记录事件数量？」观察同一个会话如何延续。输入 `/exit` 退出。

### 浏览器对话

```bash
./execute
```

打开 [127.0.0.1:8765](http://127.0.0.1:8765)，填写本机工作区的绝对路径和 API Key，选择模型后点击「应用配置」。网页使用独立的内存配置。按 `Ctrl+C` 停止服务，端口冲突时可用 `./execute --port 0` 自动选择端口。

### 自定义模型请求

```bash
cp -n deepseek.config.example.json deepseek.config.json
chmod 600 deepseek.config.json
python3 -m stone_agent --workspace ./stone_agent --config deepseek.config.json
```

[示例配置](deepseek.config.example.json) 采用 `deepseek-flash`，启用思考并使用非流式返回。可调整 `model`、`thinking`、`reasoning_effort` 和 `stream`。命令行依次尝试环境变量 `DEEPSEEK_API_KEY`、本地配置中的 `api_key` 和交互式输入。`cp -n` 保留已有配置。

> **工作区与隐私**　文件工具只读，读取的内容可能随请求发送到模型服务。请只选择允许分享的目录。`.gitignore` 只控制 Git 收录哪些文件，无法阻止工具读取工作区内的密钥。使用上面的 `./stone_agent` 作为工作区，可以把根目录的本地配置留在工作区之外。

## 跟读一次执行

从 [runner.py](stone_agent/runner.py) 的 `run_agent()` 开始。网页与命令行共用这个入口。

```python
start = len(agent.session.events)
agent.submit(message)
agent.run()
return agent.session.events[start:]
```

`submit()` 把用户输入放进 Inbox。`run()` 驱动循环。最后一行只返回这次运行新增的事件，之前的历史仍保留在会话中。

```mermaid
flowchart TD
    A["submit · 用户输入"] --> B["Inbox · next_turn"]
    B --> C["开始 Turn"]
    C --> D["claim · 领取输入并执行 pre_step"]
    D --> E["step/start · 确认领取"]
    E --> F["将输入写入 Session，构建模型请求"]
    F --> G["记录 assistant 消息"]
    G --> H{"模型请求工具？"}
    H -->|是| I["执行工具，结果写入 Session"]
    I -->|需要模型继续处理| D
    H -->|否| J["执行 turn_stopping Hook"]
    J -->|有补充输入| D
    J -->|无补充输入| K["结束 Turn"]
```

图中展示常见路径。理解循环时，先区分下面三件事。

| 观察对象 | 它回答的问题 | 去哪里看 |
| --- | --- | --- |
| Inbox | 这一步新领到了哪些输入？ | [claim、settle_claim、return_claims](stone_agent/inbox.py) |
| Session | 在此之前发生了什么？ | [SessionLog 与 derive_messages](stone_agent/messages.py) |
| 模型请求 | 模型这次能看到哪些消息和工具？ | [请求组装](stone_agent/loop.py) 与 [DeepSeek 适配器](stone_agent/deepseek.py) |

一个 **Turn** 可以包含多个 **Step**。通常每步请求一次模型，模型也可以在一次回复中提出多个工具调用。普通工具结果直接写入 Session，工具提供的额外上下文才会排入 `next_step`。这就解释了为什么 `claimed = []` 时模型仍能继续处理工具结果。

## 五轮对话实验

[实验脚本](stone_agent/examples/five_turn_dialogue.py) 依次提交五个问题，让模型读取本项目源码。运行前按上面的配置步骤准备本地 JSON。输出单独保存，以免覆盖已有记录。

```bash
mkdir -p chat_demo
python3 -m stone_agent.examples.five_turn_dialogue --output chat_demo/run.json
```

在一次真实运行中，第二轮用了四步才完成。工作区已经指向包目录，模型第一次又加了一层目录名，两个工具都报告路径错误。

| 第二轮 | Inbox 新领取 | 请求中的消息总数 | 这一步发生了什么 |
| --- | --- | ---: | --- |
| Step 1 | 读取 runner.py 的问题 | 7 | 模型请求文件信息和内容，两次调用均因路径错误失败 |
| Step 2 | `[]` | 10 | 模型看到两条报错，调用 `list_files(".")` 检查目录 |
| Step 3 | `[]` | 12 | 模型从目录列表确认路径，重新读取 `runner.py` |
| Step 4 | `[]` | 15 | 模型根据成功返回的文件信息和源码回答问题 |

**为什么从 7 条变成 10 条？** 上一步留下了一条含两个 `tool_calls` 的 assistant 消息，以及两条分别匹配 `tool_call_id` 的 tool 消息。下一次请求包含这三条新增记录。每次运行的模型决策可能不同，表中的步数和错误仅代表这次观察。

第四轮可以观察另一种继续执行的原因。模型回答后，`turn_stopping` Hook 主动补问「即使下一步没有领到新消息，模型为何还能看到刚执行完的工具结果？」。这条补充输入经过 `next_step`，在同一轮内被领取。

用下面的脚本快速对照自己运行时每一步的领取结果和请求长度。

```bash
python3 - <<'PY'
import json
from pathlib import Path

trace = json.loads(Path("chat_demo/run.json").read_text(encoding="utf-8"))
for turn in trace["turns"]:
    for claim, request in zip(turn["claims"], turn["model_requests"], strict=True):
        ids = [message["id"] for message in claim["claimed"]]
        print(f'T{turn["turn"]} / Step {claim["step"]}  '
              f'claimed={ids}  messages={request["message_count"]}')
PY
```

导出文件是调试记录。`claims` 和 `session_events` 方便研究运行过程，`model_requests[].new_messages` 只记录相对上次请求新增的消息，原始推理内容已省略。工具返回的源码和路径仍可能保留在记录中，分享前请检查。

## 源码阅读路线

| 顺序 | 文件 | 建议带着什么问题读 |
| --- | --- | --- |
| 01 | [runner.py](stone_agent/runner.py) | 谁先调用 `submit()`，谁启动 `run()`？ |
| 02 | [loop.py](stone_agent/loop.py) | 外层怎样开启 Turn，内层怎样决定继续 Step？ |
| 03 | [inbox.py](stone_agent/inbox.py) | 输入何时被领取、确认，开步前抛异常又如何退回？ |
| 04 | [messages.py](stone_agent/messages.py) | 哪些事件能成为下一次请求中的消息？ |
| 05 | [model.py](stone_agent/model.py) · [deepseek.py](stone_agent/deepseek.py) | 如何把模型响应还原成文本和工具调用？ |
| 06 | [tools.py](stone_agent/tools.py) · [workspace.py](stone_agent/workspace.py) | 工具参数、返回值和错误如何传回模型？ |
| 07 | [hooks.py](stone_agent/hooks.py) · [五轮实验](stone_agent/examples/five_turn_dialogue.py) | 如何在不改动主循环的情况下观察或追加输入？ |

想在调试器中重复走同一条路径时，可以运行 `python3 -m stone_agent.demo`。这个辅助示例使用预设响应，展示两条排队消息和一次 `pre_step` 拒绝，无需联网。

### 当前研究边界

当前版本使用同步循环、串行工具执行和内存会话。工作区提供 `list_files`、`file_info`、`read_file`、`read_lines`、`search_text` 五个只读工具。后续值得研究的问题包括并行执行时如何保持工具结果顺序、如何从持久化事件恢复 Inbox，以及中断时如何补齐未完成的工具调用。

## 参考项目

StoneAgent 是独立的 Python 学习项目。以下链接指向阅读时使用的源码版本，方便逐段对照。运行本项目无需安装这些仓库。

| 项目 | 参考关系 | 推荐对照内容 |
| --- | --- | --- |
| [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness) | 核心流程的主要设计参考 | [Turn 与 Step 循环](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/core/agent-loop/src/agent.ts#L315-L384)、[Inbox 领取与回退](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/core/agent-loop/src/inbox.ts)、[工具结果记录](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/core/tools/src/batch.ts#L236-L269) |
| [OpenAI Codex](https://github.com/openai/codex) | 运行时架构对照阅读 | 比较 Rust 实现中的 [run_turn](https://github.com/openai/codex/blob/50ee3c0e537f6b02f720cb90cfa6369841275239/codex-rs/core/src/session/turn.rs#L234) 与 [工具路由](https://github.com/openai/codex/blob/50ee3c0e537f6b02f720cb90cfa6369841275239/codex-rs/core/src/tools/router.rs) |
| [dsh-superagent-prototype](https://github.com/deepseek-ai/dsh-superagent-prototype) | 应用层研究案例 | 阅读[任务执行与恢复](https://github.com/deepseek-ai/dsh-superagent-prototype/blob/8c32a9dc5d72c033816c6a8110b37f40cf94fba4/docs/003-execution.md)，理解长期任务如何绑定执行会话和工作目录 |

一个适合动手验证的差异是 `step/start`。DeepSeek Harness 通过 Inbox 投影处理事件，更新待确认的领取记录。StoneAgent 在写入事件后显式调用 `settle_claim()`。可以分别在两处打断点，比较相同的时序如何用不同方式实现。

DeepSeek Harness 的版权及 MIT 许可声明见 [第三方许可文件](third_party/DeepSeek-Harness-LICENSE)。
