"""会话事件与 JSON 之间的转换和字段校验。"""

from __future__ import annotations

import json
from typing import Any

from stone_agent.messages import AssistantMessage, ContentBlock, SystemMessage, TextBlock, ToolCallBlock, UserMessage
from stone_agent.session.events import SessionEvent


def _encode_block(block: ContentBlock) -> dict[str, Any]:
    if isinstance(block, TextBlock):
        return {"type": "text", "text": block.text}
    if isinstance(block, ToolCallBlock):
        return {
            "type": "tool-call",
            "id": block.id,
            "name": block.name,
            "arguments": block.arguments,
        }
    raise TypeError(f"unsupported content block: {type(block).__name__}")


def _decode_block(raw: Any) -> ContentBlock:
    if not isinstance(raw, dict):
        raise ValueError("content block must be an object")
    kind = raw.get("type")
    if kind == "text":
        text = raw.get("text")
        if not isinstance(text, str):
            raise ValueError("text block requires string text")
        return TextBlock(text=text)
    if kind == "tool-call":
        call_id = raw.get("id")
        name = raw.get("name")
        arguments = raw.get("arguments")
        if not isinstance(call_id, str) or not isinstance(name, str) or not isinstance(arguments, dict):
            raise ValueError("tool-call block requires id, name, and arguments object")
        return ToolCallBlock(id=call_id, name=name, arguments=arguments)
    raise ValueError(f"unknown content block type: {kind!r}")


def _encode_user_message(message: UserMessage) -> dict[str, Any]:
    return {"id": message.id, "text": message.text, "source": message.source}


def _decode_user_message(raw: Any) -> UserMessage:
    if isinstance(raw, UserMessage):
        return raw
    if not isinstance(raw, dict):
        raise ValueError("user message must be an object")
    msg_id = raw.get("id")
    text = raw.get("text")
    source = raw.get("source", "user")
    if not isinstance(msg_id, str) or not isinstance(text, str):
        raise ValueError("user message requires string id and text")
    if source not in ("user", "runtime-context", "tool-context"):
        raise ValueError(f"invalid user message source: {source!r}")
    return UserMessage(id=msg_id, text=text, source=source)


def _encode_system_message(message: SystemMessage) -> dict[str, Any]:
    return {"text": message.text}


def _decode_system_message(raw: Any) -> SystemMessage:
    if isinstance(raw, SystemMessage):
        return raw
    if not isinstance(raw, dict) or not isinstance(raw.get("text"), str):
        raise ValueError("system message requires string text")
    return SystemMessage(text=raw["text"])


def _encode_assistant_message(message: AssistantMessage) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "content": [_encode_block(block) for block in message.content],
        "provider": message.provider,
        "model": message.model,
    }
    if message.reasoning_content is not None:
        payload["reasoning_content"] = message.reasoning_content
    return payload


def _decode_assistant_message(raw: Any) -> AssistantMessage:
    if isinstance(raw, AssistantMessage):
        return raw
    if not isinstance(raw, dict):
        raise ValueError("assistant message must be an object")
    content_raw = raw.get("content")
    provider = raw.get("provider")
    model = raw.get("model")
    reasoning_content = raw.get("reasoning_content")
    if not isinstance(content_raw, list) or not isinstance(provider, str) or not isinstance(model, str):
        raise ValueError("assistant message requires content, provider, and model")
    if reasoning_content is not None and not isinstance(reasoning_content, str):
        raise ValueError("reasoning_content must be a string or null")
    return AssistantMessage(
        content=tuple(_decode_block(item) for item in content_raw),
        provider=provider,
        model=model,
        reasoning_content=reasoning_content,
    )


def encode_event(event: SessionEvent) -> dict[str, Any]:
    """将 SessionEvent 编码为纯 JSON 可序列化字典。"""
    data = dict(event.data)
    if event.type == "system/message":
        data["message"] = _encode_system_message(data["message"])
    elif event.type == "user/message":
        data["message"] = _encode_user_message(data["message"])
    elif event.type in ("step/input-committed", "agent/inbox/settled"):
        data["claimed_ids"] = list(data["claimed_ids"])
        if event.type == "step/input-committed":
            data["messages"] = [_encode_user_message(item) for item in data["messages"]]
    elif event.type == "assistant/message":
        data["message"] = _encode_assistant_message(data["message"])
    elif event.type == "agent/inbox/spliced":
        data["inserted"] = [_encode_user_message(item) for item in data.get("inserted", ())]
    return {"seq": event.seq, "type": event.type, "data": data}


def decode_event(raw: Any) -> SessionEvent:
    """从 JSON 字典解码并校验 SessionEvent。"""
    if not isinstance(raw, dict):
        raise ValueError("session event must be a JSON object")
    seq = raw.get("seq")
    event_type = raw.get("type")
    data_raw = raw.get("data", {})
    if type(seq) is not int or seq < 1:
        raise ValueError("session event seq must be a positive integer")
    if not isinstance(event_type, str) or not event_type:
        raise ValueError("session event type must be a non-empty string")
    if not isinstance(data_raw, dict):
        raise ValueError("session event data must be an object")

    data = dict(data_raw)
    if event_type in ("turn/start", "turn/end", "step/start", "step/end", "step/input-committed"):
        if type(data.get("turn")) is not int or data["turn"] < 1:
            raise ValueError(f"{event_type} requires a positive turn number")
        if event_type.startswith("step/") and (type(data.get("step")) is not int or data["step"] < 1):
            raise ValueError(f"{event_type} requires a positive step number")
    if event_type in ("tool/call", "tool/result"):
        if not all(isinstance(data.get(key), str) for key in ("call_id", "name")):
            raise ValueError(f"{event_type} requires a call ID and tool name")
        if event_type == "tool/result" and not isinstance(data.get("output"), str):
            raise ValueError("tool/result requires string output")
    if event_type == "system/message":
        data["message"] = _decode_system_message(data.get("message"))
    elif event_type == "user/message":
        data["message"] = _decode_user_message(data.get("message"))
    elif event_type in ("step/input-committed", "agent/inbox/settled"):
        ids = data.get("claimed_ids")
        if not isinstance(ids, list) or not all(isinstance(item, str) for item in ids):
            raise ValueError("claimed_ids must be a list of message IDs")
        data["claimed_ids"] = tuple(ids)
        if event_type == "step/input-committed":
            if not isinstance(data.get("messages"), list):
                raise ValueError("step/input-committed requires a list of messages")
            data["messages"] = tuple(_decode_user_message(item) for item in data["messages"])
        elif data.get("outcome") not in ("consumed", "rejected", "empty-enter", "canceled", "review"):
            raise ValueError("invalid claim outcome")
        elif data["outcome"] == "review":
            originals = data.get("originals")
            if not isinstance(originals, list) or len(originals) != len(ids) or not all(isinstance(s, str) for s in originals):
                raise ValueError("review requires original text for each claim")
    elif event_type == "assistant/message":
        data["message"] = _decode_assistant_message(data.get("message"))
    elif event_type == "agent/inbox/spliced":
        inserted_raw = data.get("inserted", [])
        if not isinstance(inserted_raw, list):
            raise ValueError("agent/inbox/spliced inserted must be a list")
        data["inserted"] = tuple(_decode_user_message(item) for item in inserted_raw)
    return SessionEvent(seq=seq, type=event_type, data=data)


def event_to_json(event: SessionEvent) -> str:
    return json.dumps(encode_event(event), ensure_ascii=False)


def event_from_json(line: str) -> SessionEvent:
    return decode_event(json.loads(line))
