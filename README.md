<p align="center">
  <img src="src/stone_agent/web_assets/logo.png" width="168" height="168" alt="一朵红玫瑰从翻滚的石头上绽放">
</p>

<h1 align="center">StoneAgent</h1>

<p align="center"><em>每一步，都多懂一点。</em></p>

<p align="center">
  <strong>简体中文</strong> · <a href="README.en.md" lang="en">English</a>
</p>

<p align="center">
  <a href="#项目愿景">项目愿景</a> &nbsp;·&nbsp;
  <a href="#运行架构">运行架构</a> &nbsp;·&nbsp;
  <a href="#发展路线">发展路线</a> &nbsp;·&nbsp;
  <a href="#开始使用">开始使用</a>
</p>

---

## 项目愿景

**StoneAgent 是一个用 Python 构建的 Agent Harness。** 我们希望让开发者既能用它完成真实工作，也能读懂一个 Agent 如何做出决定、调用工具，并在任务中断后继续推进。

模型决定下一步想做什么，Harness 负责把这个决定变成可控的行动。它决定模型能看到哪些信息、工具可以访问哪些资源、哪些操作需要确认，以及一次失败会给后续步骤留下什么。

我们从一个工作区里的单个 Agent 出发，逐步走向可恢复的长任务和多 Agent 协作。每增加一项能力，都希望能从执行记录里回答三个问题。**当时看到了什么？做了什么？为什么能继续？**

## 运行架构

今天，StoneAgent 可以通过命令行或本地网页连接 DeepSeek，读取、搜索工作区文件，并结合工具返回的内容继续对话。两个入口共用同一套 Python 循环，当前会话保存在内存中，工作区工具只读。

| 组件 | 承担的职责 |
| --- | --- |
| [Agent Loop](src/stone_agent/loop.py) | 驱动轮次和步骤，决定何时再次请求模型、执行工具或结束当前轮次。 |
| [Inbox](src/stone_agent/inbox.py) · [Hooks](src/stone_agent/hooks.py) | 区分下一轮的用户请求与当前任务的补充信息，在执行边界接入自定义行为。 |
| [Session](src/stone_agent/messages.py) | 记录消息、工具结果与失败尝试，从事件中提取下一次请求需要的历史。 |
| [Model](src/stone_agent/model.py) · [DeepSeek](src/stone_agent/deepseek.py) | 将模型返回的文本、工具调用和结束原因转换成循环可以处理的事件。 |
| [Tools](src/stone_agent/tools.py) · [Workspace](src/stone_agent/workspace.py) | 注册工具，在指定目录内执行文件操作，用调用 ID 将结果交还给模型。 |

## 发展路线

| 阶段 | 希望解决的问题 |
| --- | --- |
| **近期 · 会话恢复** | 关闭程序后，怎样接着处理排队中的请求，并识别上一次执行停在了哪里？ |
| **随后 · 执行控制与上下文** | 如何取消任务、限制重复调用，并让长对话在有限的上下文中保留关键决定？ |
| **工具与扩展** | 如何在明确的权限下编辑文件、运行命令，接入 Skills 和 MCP 工具？ |
| **长期 · 任务协作** | 如何让后台任务与多个 Agent 分工、交接进度，并让用户追踪每个结果的来源？ |

[完整路线图与 DeepSeek Harness 对照](ROADMAP.md)

## 开始使用

在仓库根目录使用 Python 3.10+ 启动本地网页。

```bash
./execute
```

打开终端显示的地址，填写 DeepSeek API Key，选择允许分享的工作区。工具读取的内容可能随请求发送给模型。首次使用可以选择 `src/stone_agent`，请 Agent 解释它自己的[运行入口](src/stone_agent/runner.py)。

[运行与配置](chapters/01-getting-started.md) · [循环](chapters/02-agent-loop.md) · [收件箱与扩展点](chapters/03-inbox.md) · [会话与工具](chapters/04-session-tools.md) · [五轮对话实验](chapters/05-five-turns.md) · [开源项目对照](chapters/06-references.md)

## 许可与品牌

StoneAgent 的代码和文档采用 [MIT 许可证](LICENSE)。Logo 是独立的品牌资产，适用[品牌使用规范](BRAND.md)，不在 MIT 授权范围内。第三方材料见 [DeepSeek Harness 许可声明](third_party/DeepSeek-Harness-LICENSE)。
