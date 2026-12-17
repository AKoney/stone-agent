<p align="center">
  <img src="src/stone_agent/web_assets/logo.png" width="168" height="168" alt="A red rose blooming from a rolling stone">
</p>

<h1 align="center">StoneAgent</h1>

<p align="center"><em>Learn with every step.</em></p>

<p align="center">
  <a href="README.md" lang="zh-CN">简体中文</a> · <strong>English</strong>
</p>

<p align="center">
  <a href="#run-a-turn-offline">Offline demo</a> &nbsp;·&nbsp;
  <a href="#connect-to-deepseek">Local chat</a> &nbsp;·&nbsp;
  <a href="#reading-guide">Reading guide</a> &nbsp;·&nbsp;
  <a href="CONTRIBUTING.md">Contribute</a>
</p>

---

StoneAgent is a Python project for studying and building an **agent harness**. A harness is the software around a model that assembles context, runs tools, records what happened, and helps the agent recover from errors.

We start with a working loop and build the rest of the harness one piece at a time. Each step explores a concrete question through code, experiments, and execution traces.

## Run a turn offline

**Why does one question take two model calls?**

Run this from the repository root with **Python 3.10+**. The demo uses the standard library, scripted model responses, and a simulated file. It needs no API key.

```bash
PYTHONPATH=src python3 examples/run_agent.py
```

```text
  live  agent/pre-step  turn=1 step=1 claimed=1
  live  agent/pre-step  turn=1 step=2 claimed=0
README 说明：先把输入写入会话日志，再从日志构造下一次模型请求。
```

The last line says that the agent records its input in the session log, then builds the next request from that log.

Look at **`claimed=0`** on the second line. In step one, the model asks to read the README and the tool writes its result to the log. In step two, the inbox is empty, but the file contents are already in the model's history. The model can answer without another user message.

For the full trace, run the example below. Find the `tool/result` between two `assistant/message` events, then watch when the agent picks up the second user message.

```bash
PYTHONPATH=src python3 examples/scripted_loop.py
```

## Connect to DeepSeek

```bash
./execute
```

Open the local URL printed in your terminal. In the Chinese interface, set **工作区路径** (workspace) to `src/stone_agent`, enter your DeepSeek API key, and click **应用配置** (apply). Try asking this question.

> Read runner.py. Why does run_agent() count the events before submitting the message?

The tools have read-only access to the workspace. File contents may be sent to the model, and API calls may incur charges. Choose a directory you are comfortable sharing. Press `Ctrl+C` to stop the server. See [CLI and configuration](chapters/01-getting-started.md) for more options.

## Reading guide

Start with [`run_agent()`](src/stone_agent/runner.py). Follow `submit()` and `run()` into the agent loop. The six chapters below are in Chinese.

| Chapter | Question to explore |
| --- | --- |
| [Setup](chapters/01-getting-started.md) | How do you switch between scripted replies and a live model? |
| [Agent loop](chapters/02-agent-loop.md) | When does a turn need another step? |
| [Inbox and hooks](chapters/03-inbox.md) | What happens to a claimed message if a hook raises an exception? |
| [Session and tools](chapters/04-session-tools.md) | How does the model match each tool result to its call? |
| [Five-turn experiment](chapters/05-five-turns.md) | How can a request trace reveal a file path correction? |
| [Other implementations](chapters/06-references.md) | How do DeepSeek Harness, OpenAI Codex, and dsh-superagent handle these decisions? |

## Try a change

Edit a scripted reply in [`scripted_loop.py`](examples/scripted_loop.py), rerun the demo, then check the message order and tool calls with the offline test suite.

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

To omit `PYTHONPATH=src` in future runs, activate your Python environment and run `python -m pip install -e .` once. See the [contributing guide](CONTRIBUTING.md) for details.

## License and brand

StoneAgent's code and documentation are available under the [MIT License](LICENSE). The logo is excluded from the MIT grant and governed by the [brand guidelines](BRAND.md#english). For third-party material, see the [DeepSeek Harness notice](third_party/DeepSeek-Harness-LICENSE).
