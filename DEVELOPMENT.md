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

## 提交前检查

- 运行测试和受影响的示例。修改网页时，用 `./execute` 启动本地服务并检查页面。
- 用户可见行为改变时，更新对应章节。新增章节时，检查前后章导航。
- 说明改动解决的问题、如何复现和验证。真实模型输出可能变化，优先断言角色、事件顺序和调用 ID。
- 使用 `git diff --check` 检查格式，并用 `git status --short` 确认不包含私有配置、密钥或原始对话。
