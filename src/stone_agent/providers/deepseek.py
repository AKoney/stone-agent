"""DeepSeek 的 OpenAI 兼容 Chat Completions 适配器。"""

from __future__ import annotations

import json
import socket
import ssl
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from http.client import HTTPException, IncompleteRead
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

from stone_agent.context.budget import ContextBudget
from stone_agent.messages import TextBlock, ToolCallBlock
from stone_agent.policies.retry import http_error_kind
from stone_agent.providers.base import ErrorKind, Finish, LlmRequest, PreparedLlmCall, StreamChunk, TokenUsage
from stone_agent.providers.chat import chat_input, chat_messages as _api_messages

DEFAULT_BASE_URL = "https://api.deepseek.com"
MODELS = ("deepseek-flash", "deepseek-v4-pro")
# 官方模型的窗口见 https://api-docs.deepseek.com/quick_start/pricing
DEFAULT_CONTEXT_BUDGET = ContextBudget(window=1_000_000, reserved_output=32_768, safety_margin=4_096)


def _retry_after(value: str | None) -> float | None:
    """Retry-After 可以是秒数或 HTTP 日期。无效字段使用本地退避。"""
    if not value:
        return None
    value = value.strip()
    if value.isascii() and value.isdigit():
        return float(value)
    try:
        when = parsedate_to_datetime(value)
        return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())
    except (ValueError, OverflowError, TypeError):
        return None


def _transport_error(error: BaseException) -> ErrorKind:
    cause = error.reason if isinstance(error, URLError) else error
    if isinstance(cause, ssl.SSLError):
        return "configuration"
    if isinstance(cause, TimeoutError):
        return "timeout"
    if isinstance(cause, socket.gaierror):
        return "connection" if cause.errno == socket.EAI_AGAIN else "configuration"
    if isinstance(cause, (ConnectionError, IncompleteRead)):
        return "connection"
    return "unknown"


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Authorization 只发送给用户配置的地址。
        return None


@dataclass
class _PendingToolCall:
    id: str = ""
    name: str = ""
    arguments: list[str] = field(default_factory=list)

    def to_block(self) -> ToolCallBlock:
        try:
            arguments = json.loads("".join(self.arguments))
        except json.JSONDecodeError:
            raise ValueError(f"工具 {self.name} 的参数不是完整的 JSON") from None
        if not self.id or not self.name or not isinstance(arguments, dict):
            raise ValueError("DeepSeek 返回了不完整的工具调用")
        return ToolCallBlock(self.id, self.name, arguments)


def _usage(raw: object) -> TokenUsage | None:
    if not isinstance(raw, dict):
        return None
    prompt, completion = raw.get("prompt_tokens"), raw.get("completion_tokens")
    if any(type(value) is not int or value < 0 for value in (prompt, completion)):
        return None
    return TokenUsage(prompt, completion)


def _response_chunks(lines: Iterator[bytes]) -> Iterator[StreamChunk]:
    pending_calls: dict[int, _PendingToolCall] = {}
    usage = None
    reason = None
    complete = False
    for line in lines:
        if not line.startswith(b"data:"):
            continue
        data = line[5:].strip()
        if data == b"[DONE]":
            complete = True
            break
        event = json.loads(data)
        if event.get("error"):
            raise ValueError("DeepSeek 返回了流式错误")
        usage = _usage(event.get("usage")) or usage
        for choice in event.get("choices", []):
            delta = choice.get("delta") or {}
            if text := delta.get("content"):
                yield StreamChunk(block=TextBlock(text))
            if delta.get("reasoning_content") is not None:
                yield StreamChunk(reasoning_content=delta["reasoning_content"])
            for part in delta.get("tool_calls") or []:
                call = pending_calls.setdefault(part["index"], _PendingToolCall())
                function = part.get("function") or {}
                if part.get("id"):
                    call.id = part["id"]
                if function.get("name"):
                    call.name = function["name"]
                if function.get("arguments"):
                    call.arguments.append(function["arguments"])
            if choice.get("finish_reason") is not None:
                reason = choice["finish_reason"]

    if not complete:
        raise ConnectionError("DeepSeek 响应在结束前中断")
    if reason is None:
        raise ValueError("DeepSeek 响应在结束前中断")
    yield from _finish_chunks(reason, pending_calls, usage)


def _finish_chunks(
    reason: str, calls: dict[int, _PendingToolCall], usage: TokenUsage | None = None,
) -> Iterator[StreamChunk]:
    if reason == "length":
        yield StreamChunk(finish=Finish("max-tokens"), usage=usage)
        return
    if reason not in ("stop", "tool_calls"):
        raise ValueError(f"DeepSeek 提前结束响应（{reason}）")
    if reason == "tool_calls" and not calls:
        raise ValueError("DeepSeek 未返回工具调用内容")
    for index in sorted(calls):
        yield StreamChunk(block=calls[index].to_block())
    yield StreamChunk(finish=Finish("stop"), usage=usage)


def _completion_chunks(response: dict) -> Iterator[StreamChunk]:
    if response.get("error") or not response.get("choices"):
        raise ValueError("DeepSeek 未返回模型回复")
    choice = response["choices"][0]
    message = choice["message"]
    reason = choice["finish_reason"]
    if text := message.get("content"):
        yield StreamChunk(block=TextBlock(text))
    if message.get("reasoning_content") is not None:
        yield StreamChunk(reasoning_content=message["reasoning_content"])
    calls = {}
    for index, call in enumerate((message.get("tool_calls") or []) if reason in ("stop", "tool_calls") else ()):
        function = call["function"]
        calls[index] = _PendingToolCall(call["id"], function["name"], [function["arguments"]])
    yield from _finish_chunks(reason, calls, _usage(response.get("usage")))


class DeepSeekModel(PreparedLlmCall):
    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str = DEFAULT_BASE_URL,
        *,
        thinking: bool = False,
        reasoning_effort: str | None = None,
        stream: bool = True,
    ) -> None:
        super().__init__(provider="deepseek", model=model)
        if base_url.rstrip("/") == DEFAULT_BASE_URL and model in MODELS:
            self.context_budget = DEFAULT_CONTEXT_BUDGET
        if not api_key or not api_key.isascii() or not api_key.isprintable() or " " in api_key:
            raise ValueError("API Key 必须是非空且不含空白的字符串")
        parsed = urlsplit(base_url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None:
            raise ValueError("API 地址必须是 HTTPS URL，且不能包含用户名或密码")
        if parsed.query or parsed.fragment:
            raise ValueError("API 地址不能包含查询参数或片段")
        self._endpoint = base_url.rstrip("/") + "/chat/completions"
        self._api_key = api_key
        self._thinking = thinking
        self._reasoning_effort = reasoning_effort
        self._stream_response = stream
        context = ssl.create_default_context()
        mac_ca_file = Path("/etc/ssl/cert.pem")
        if sys.platform == "darwin" and not context.get_ca_certs() and mac_ca_file.is_file():
            context.load_verify_locations(cafile=str(mac_ca_file))
        self._http = build_opener(_NoRedirect(), HTTPSHandler(context=context))

    def prepare(self) -> PreparedLlmCall:
        return self

    def stream(self, request: LlmRequest) -> Iterator[StreamChunk]:
        payload = {
            "model": request.model,
            **chat_input(request),
            "stream": self._stream_response,
            "thinking": {"type": "enabled" if self._thinking else "disabled"},
        }
        if self._thinking and self._reasoning_effort is not None:
            payload["reasoning_effort"] = self._reasoning_effort
        if request.max_output_tokens is not None:
            payload["max_tokens"] = request.max_output_tokens
        http_request = Request(
            self._endpoint,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
                "Accept": "text/event-stream" if self._stream_response else "application/json",
            },
            method="POST",
        )
        try:
            with self._http.open(http_request, timeout=120) as response:
                if self._stream_response:
                    yield from _response_chunks(response)
                else:
                    yield from _completion_chunks(json.load(response))
        except HTTPError as error:
            error.close()
            retry_after = _retry_after(error.headers.get("Retry-After") if error.headers else None)
            detail = {
                401: "请检查 API Key",
                402: "请检查账户余额",
                403: "无权访问该模型",
                429: "请求过于频繁，请稍后再试",
            }.get(error.code, "请求失败")
            yield StreamChunk(finish=Finish(
                "error", f"DeepSeek HTTP {error.code}，{detail}",
                error_kind=http_error_kind(error.code), status_code=error.code, retry_after=retry_after,
            ))
        except (URLError, OSError, HTTPException) as error:
            yield StreamChunk(finish=Finish("error", "DeepSeek 连接失败或超时", error_kind=_transport_error(error)))
        except (json.JSONDecodeError, KeyError, TypeError, AttributeError, IndexError):
            yield StreamChunk(finish=Finish("error", "DeepSeek 响应格式无效", error_kind="invalid_response"))
        except ValueError as error:
            yield StreamChunk(finish=Finish("error", str(error), error_kind="invalid_response"))
