<p align="center">
  <img src="src/stone_agent/web_assets/logo.png" width="168" height="168" alt="A red rose blooming from a rolling stone">
</p>

<h1 align="center">StoneAgent</h1>

<p align="center"><em>Learn with every step.</em></p>

<p align="center">
  <a href="README.md" lang="zh-CN">简体中文</a> · <strong>English</strong>
</p>

<p align="center">
  <a href="#vision">Vision</a> &nbsp;·&nbsp;
  <a href="#architecture">Architecture</a> &nbsp;·&nbsp;
  <a href="#roadmap">Roadmap</a> &nbsp;·&nbsp;
  <a href="#get-started">Get started</a>
</p>

---

## Vision

**StoneAgent is an agent harness built in Python.** Our goal is to help developers put agents to work and understand how they make decisions, use tools, and recover when a task is interrupted.

The model proposes the next action. The harness determines what information reaches the model, which resources a tool can access, when to ask for approval, and what the next step can learn from a failure.

We are starting with one agent in a local workspace. As we build toward long-running tasks and collaboration across agents, the execution record should answer three questions. **What did the agent see? What did it do? What allowed it to continue?**

## Architecture

Today you can connect to DeepSeek from the CLI or local web app, inspect and search workspace files, and ask follow-up questions about the results. Both interfaces use the same Python loop. Sessions live in memory and workspace tools have read-only access.

| Component | Responsibility |
| --- | --- |
| [Agent loop](src/stone_agent/loop.py) | Drive turns and steps, dispatch tool calls, and decide when to call the model again or end the turn. |
| [Inbox](src/stone_agent/inbox.py) · [Hooks](src/stone_agent/hooks.py) | Queue new requests separately from updates to the current task and let extensions act at step boundaries. |
| [Session](src/stone_agent/messages.py) | Record messages, tool results, and failed attempts, then derive the history for the next model request. |
| [Model](src/stone_agent/model.py) · [DeepSeek](src/stone_agent/deepseek.py) | Translate provider responses into text, tool calls, and completion signals the loop understands. |
| [Tools](src/stone_agent/tools.py) · [Workspace](src/stone_agent/workspace.py) | Register tools, scope file access to a chosen directory, and match each result to its call ID. |

## Roadmap

| Stage | Design question |
| --- | --- |
| **Next · Session recovery** | After a restart, how can the agent recover queued requests and tell where the previous run stopped? |
| **Execution and context** | How can a user cancel work, limit repeated calls, and preserve key decisions as a conversation outgrows the context window? |
| **Tools and extensions** | How can agents edit files, execute commands, and use skills and MCP tools under explicit permissions? |
| **Long term · Coordination** | How can background jobs and multiple agents hand off work while keeping the origin of each result visible? |

[Detailed roadmap and comparison with DeepSeek Harness (Chinese)](ROADMAP.md)

## Get started

From the repository root, launch the local web app with Python 3.10 or later.

```bash
./execute
```

Open the URL printed in your terminal. Enter your DeepSeek API key and choose a workspace you are comfortable sharing. Tool output may be sent to the model. To explore StoneAgent itself, set **工作区路径** to `src/stone_agent`, click **应用配置**, and ask the agent to explain [its own entry point](src/stone_agent/runner.py).

**Guides in Chinese** · [Setup](chapters/01-getting-started.md) · [Agent loop](chapters/02-agent-loop.md) · [Inbox and hooks](chapters/03-inbox.md) · [Session and tools](chapters/04-session-tools.md) · [Five-turn experiment](chapters/05-five-turns.md) · [Other implementations](chapters/06-references.md)

## License and brand

StoneAgent's code and documentation are available under the [MIT License](LICENSE). The logo is excluded from the MIT grant and governed by the [brand guidelines](BRAND.md#english). For third-party material, see the [DeepSeek Harness notice](third_party/DeepSeek-Harness-LICENSE).
