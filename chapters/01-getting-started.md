# 01 · 运行与配置

先选一条路径。想和模型交互就从网页或终端开始，想逐行调试就运行固定响应的示例。以下命令均在仓库根目录执行，使用 Python 3.10 或更高版本。

## 浏览器对话

```bash
./execute
```

脚本直接从 `src/` 加载代码，无需安装项目。打开终端显示的地址，默认是 [127.0.0.1:8765](http://127.0.0.1:8765)。将工作区指向本地 `src/stone_agent` 目录，填写 API Key 后应用配置。网页使用独立的内存配置。端口被占用时运行 `./execute --port 0`，按 `Ctrl+C` 结束服务。

## 终端与示例

先按[开发环境说明](../DEVELOPMENT.md#开发环境)激活已有环境或创建虚拟环境。在这个环境中执行一次可编辑安装，后续修改 Python 源码即可直接运行。

```bash
python -m pip install -e .
stone-agent --workspace ./src/stone_agent
```

`stone-agent` 和 `python -m stone_agent` 调用同一个[命令行入口](../src/stone_agent/interfaces/cli.py)。不安装也可以在仓库根目录运行 `PYTHONPATH=src python3 -m stone_agent --workspace ./src/stone_agent`。

按提示输入密钥，终端不会回显。先问「用 file_info 和 read_file 检查 core/runner.py，解释 submit 和 run 的调用顺序」。接着问「为什么要先记录事件数量？」。观察模型能否结合上一次的文件内容回答。输入 `/exit` 退出。

## 本地配置与隐私

```bash
cp -n deepseek.config.example.json deepseek.config.json
chmod 600 deepseek.config.json
stone-agent --workspace ./src/stone_agent --config deepseek.config.json
```

[配置模板](../deepseek.config.example.json) 默认使用 `deepseek-flash`、思考模式和非流式返回。可通过 `model`、`thinking`、`reasoning_effort` 和 `stream` 调整请求。密钥按环境变量 `DEEPSEEK_API_KEY`、配置中的 `api_key`、终端交互输入的顺序查找。`cp -n` 会保留已有配置。

在线对话可能产生费用。文件工具只读，但读取结果会进入模型上下文。只开放允许分享的目录，避免把包含密钥的仓库根目录当作工作区。`.gitignore` 只影响 Git 收录的文件。

## 不联网也能调试

完成可编辑安装后，任选一个示例运行。

```bash
python examples/run_agent.py
python examples/scripted_loop.py
```

[单轮示例](../examples/run_agent.py) 只打印一轮的回答和领取情况。[完整循环](../examples/scripted_loop.py) 使用预设模型与模拟工具，先演示两条排队输入，再演示 `pre_step` 拒绝。通用对话模板见[第 05 章](05-dialogue.md)。

---

[返回首页](../README.zh-CN.md) · [下一章](02-agent-loop.md)
