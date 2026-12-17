# 05 · 五轮对话实验

在同一会话中依次提出五个问题，分别观察命令行入口、Runner、Step 边界、Inbox 领取和跨轮总结。[实验脚本](../examples/five_turn_dialogue.py) 在上一轮返回之后才提交下一条用户输入。第四轮还会由 Hook 追加一次追问。

## 运行实验

先按[第 01 章](01-getting-started.md)完成可编辑安装。在仓库根目录准备配置，输出文件名可以自行修改，避免覆盖之前的实验。

```bash
cp -n deepseek.config.example.json deepseek.config.json
chmod 600 deepseek.config.json
mkdir -p chat_demo
python examples/five_turn_dialogue.py --output chat_demo/run.json
```

脚本向 DeepSeek 发送真实请求，工具只在 `src/stone_agent` 目录中读取文件。配置的 `api_key` 留空时，可以设置环境变量或在终端按提示输入。运行后的 JSON 包含模型回复和工具读取的文件内容，默认留在本地。

## 读懂第二轮的 4 个 Step

以下数据来自目录调整前的一次运行。新版实验第一轮读取 `__main__.py`，第四轮动态搜索 `claim()` 的位置。对照自己的记录时，优先看每次请求新增了什么。

工作区已经指向包目录，模型第一次又加了一层目录名，两个工具都报告路径错误。

| 第二轮 | Inbox 新领取 | 请求中的消息总数 | 这一步发生了什么 |
| --- | --- | ---: | --- |
| Step 1 | 读取 runner.py 的问题 | 7 | 模型请求文件信息和内容，两次调用均因路径错误失败 |
| Step 2 | `[]` | 10 | 模型看到两条报错，调用 `list_files(".")` 检查目录 |
| Step 3 | `[]` | 12 | 模型从目录列表确认路径，重新读取 `runner.py` |
| Step 4 | `[]` | 15 | 模型根据成功返回的文件信息和源码回答问题 |

**为什么从 7 条变成 10 条？** 上一步留下了一条含两个 `tool_calls` 的 assistant 消息，以及两条分别匹配 `tool_call_id` 的 tool 消息。下一次请求包含这三条新增记录。每次运行的模型决策可能不同，表中的步数和错误仅代表这次观察。

## 对比第四轮的 Hook 注入

模型回答后，`turn_stopping` Hook 主动补问「即使下一步没有领到新消息，模型为何还能看到刚执行完的工具结果？」。这条补充输入经过 `next_step`，在同一轮内被领取。

## 检查本次记录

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

---

[返回首页](../README.zh-CN.md) · [上一章](04-session-tools.md) · [下一章](06-references.md)
