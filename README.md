<p align="center">
  <img src="src/stone_agent/web_assets/logo.png" width="168" height="168" alt="一朵红玫瑰从翻滚的石头上绽放">
</p>

<h1 align="center">StoneAgent</h1>

<p align="center"><em>每一步，都多懂一点。</em></p>

<p align="center">
  <strong>简体中文</strong> · <a href="README.en.md" lang="en">English</a>
</p>

<p align="center">
  <a href="#离线跑一轮">离线示例</a> &nbsp;·&nbsp;
  <a href="#连接-deepseek">本地对话</a> &nbsp;·&nbsp;
  <a href="#学习路线">学习路线</a> &nbsp;·&nbsp;
  <a href="CONTRIBUTING.md">参与开发</a>
</p>

---

StoneAgent 是一个用 Python 逐步构建 **Agent Harness** 的学习与研究项目。Harness 是模型周围的运行系统，负责组织上下文、调度工具、记录执行过程，并在出错时帮助 Agent 继续完成任务。

我们从一个能运行的循环出发，逐步补全这套系统。每一步都可以用代码、实验和执行记录来研究一个具体问题。

## 离线跑一轮

**只问了一次，为什么模型会收到两次请求？**

在仓库根目录用 **Python 3.10+** 运行。示例只用标准库，模型回复和文件内容都已预设，无需 API Key。

```bash
PYTHONPATH=src python3 examples/run_agent.py
```

```text
  live  agent/pre-step  turn=1 step=1 claimed=1
  live  agent/pre-step  turn=1 step=2 claimed=0
README 说明：先把输入写入会话日志，再从日志构造下一次模型请求。
```

注意第二行的 **`claimed=0`**。第一步，模型请求读取 README，工具把结果写入会话日志。第二步，收件箱里已经没有新消息，但模型能从日志中读到文件内容，给出回答。这两步属于同一轮对话。

想看完整的事件顺序？运行下面的示例，找出 `tool/result` 出现在哪两个 `assistant/message` 之间，再看第二条用户消息何时被领取。

```bash
PYTHONPATH=src python3 examples/scripted_loop.py
```

## 连接 DeepSeek

```bash
./execute
```

打开终端显示的本机地址，工作区填 `src/stone_agent`，输入 DeepSeek API Key 并应用配置。可以从这个问题开始。

> 读一下 runner.py。为什么 run_agent() 要在提交消息前记下事件数量？

工具以只读方式访问工作区。文件内容可能随请求发送给模型，在线调用可能产生费用。请只选择允许分享的目录。按 `Ctrl+C` 停止服务。更多选项见[命令行与本地配置](chapters/01-getting-started.md)。

## 学习路线

从 [`run_agent()`](src/stone_agent/runner.py) 开始。这个入口只有四行执行代码，沿着 `submit()` 和 `run()` 就能走进循环。

| 章节 | 带着问题读源码 |
| --- | --- |
| [运行与配置](chapters/01-getting-started.md) | 如何在预设回复和真实模型之间切换？ |
| [Agent Loop](chapters/02-agent-loop.md) | 一轮对话什么时候需要再走一步？ |
| [Inbox 与 Hook](chapters/03-inbox.md) | 开步前发生异常，已经领走的消息去了哪里？ |
| [Session 与工具](chapters/04-session-tools.md) | 模型怎么知道哪个结果对应哪次工具调用？ |
| [五轮对话实验](chapters/05-five-turns.md) | 怎样从请求记录还原一次文件路径纠错？ |
| [开源项目对照](chapters/06-references.md) | DeepSeek Harness、OpenAI Codex 和 dsh-superagent 如何处理这些问题？ |

## 动手改一处

在 [`scripted_loop.py`](examples/scripted_loop.py) 中改一条预设回复，重新运行示例，再用测试检查消息顺序和工具调用。测试可以完全离线运行。

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

在常用 Python 环境中执行一次 `python -m pip install -e .`，之后就可以省略 `PYTHONPATH=src`。详见[开发环境](CONTRIBUTING.md#开发环境)。

## 许可与品牌

StoneAgent 的代码和文档采用 [MIT 许可证](LICENSE)。Logo 是独立的品牌资产，适用[品牌使用规范](BRAND.md)，不在 MIT 授权范围内。第三方材料见 [DeepSeek Harness 许可声明](third_party/DeepSeek-Harness-LICENSE)。
