"""读取 DeepSeek 的本地请求配置。"""

import json
import os
from pathlib import Path

from stone_agent.context.budget import ContextBudget
from stone_agent.providers.deepseek import DEFAULT_BASE_URL, MODELS


def parse_context_budget(value: object) -> ContextBudget:
    required = {"window", "reserved_output"}
    if not isinstance(value, dict) or not required <= value.keys() or value.keys() - required - {"safety_margin"}:
        raise ValueError("context_budget 需要 window、reserved_output，可选 safety_margin")
    return ContextBudget(**value)


def agent_options(path: Path | None = None) -> dict:
    """在入口加载本地设置。环境变量中的密钥优先。"""
    options = load_deepseek_config(path) if path else {}
    options["api_key"] = os.environ.get("DEEPSEEK_API_KEY", "").strip() or options.get("api_key", "")
    return options


def load_deepseek_config(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("DeepSeek 配置应为 JSON 对象")
    if data.keys() - {"api_key", "base_url", "model", "thinking", "reasoning_effort", "stream", "context_budget"}:
        raise ValueError("DeepSeek 配置包含未知字段")
    api_key = data.get("api_key", "")
    model = data.get("model", MODELS[0])
    base_url = data.get("base_url", DEFAULT_BASE_URL)
    thinking = data.get("thinking", {"type": "disabled"})
    reasoning_effort = data.get("reasoning_effort")
    stream = data.get("stream", True)
    if model not in MODELS or not isinstance(base_url, str):
        raise ValueError("请填写有效的 DeepSeek 模型和 base_url")
    if not isinstance(api_key, str):
        raise ValueError("api_key 必须是字符串")
    if not isinstance(thinking, dict) or thinking.get("type") not in ("enabled", "disabled"):
        raise ValueError("thinking.type 必须为 enabled 或 disabled")
    if reasoning_effort not in (None, "low", "high", "max"):
        raise ValueError("reasoning_effort 必须为 low、high 或 max")
    if type(stream) is not bool:
        raise ValueError("stream 必须为 true 或 false")
    options = {
        "api_key": api_key.strip(),
        "model": model,
        "base_url": base_url,
        "thinking": thinking["type"] == "enabled",
        "reasoning_effort": reasoning_effort,
        "stream": stream,
    }
    if "context_budget" in data:
        options["context_budget"] = parse_context_budget(data["context_budget"])
    return options
