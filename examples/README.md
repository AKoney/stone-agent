# 运行示例

在仓库根目录执行。下列命令只为本次运行指定源码路径，完成[可编辑安装](../chapters/01-getting-started.md)后可以省略 `PYTHONPATH=src`。

| 示例 | 命令 | 观察重点 |
| --- | --- | --- |
| [最小单轮](run_agent.py) | `PYTHONPATH=src python3 examples/run_agent.py` | 一次提交、两次领取和最终回答 |
| [循环与拒绝](scripted_loop.py) | `PYTHONPATH=src python3 examples/scripted_loop.py` | 两条排队消息如何分轮处理，以及拒绝发生在哪一步 |
| [五轮对话](five_turn_dialogue.py) | `PYTHONPATH=src python3 examples/five_turn_dialogue.py --help` | 先查看参数，再按[实验说明](../chapters/05-five-turns.md)生成真实请求记录 |

前两个示例使用固定响应和模拟文件内容。五轮实验调用 DeepSeek API 并读取本地源码，可能产生费用。
