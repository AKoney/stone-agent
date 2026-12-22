"""Chat Completions 的模型输入格式，供适配器和上下文计量共用。"""

import json

from stone_agent.messages import AssistantMessage, SystemMessage, TextBlock, ToolCallBlock, UserMessage
from stone_agent.providers.base import LlmRequest


def chat_messages(request: LlmRequest) -> list[dict]:
    messages = []
    for item in request.messages:
        if isinstance(item, (SystemMessage, UserMessage)):
            role = "system" if isinstance(item, SystemMessage) else "user"
            messages.append({"role": role, "content": item.text})
        elif isinstance(item, AssistantMessage):
            text = "".join(block.text for block in item.content if isinstance(block, TextBlock))
            tool_calls = [
                {
                    "id": block.id,
                    "type": "function",
                    "function": {
                        "name": block.name,
                        "arguments": json.dumps(block.arguments, ensure_ascii=False),
                    },
                }
                for block in item.content if isinstance(block, ToolCallBlock)
            ]
            message = {"role": "assistant", "content": text or (None if tool_calls else "")}
            if tool_calls:
                message["tool_calls"] = tool_calls
            if item.reasoning_content is not None:
                message["reasoning_content"] = item.reasoning_content
            messages.append(message)
        else:
            call_id, _, output = item
            messages.append({"role": "tool", "tool_call_id": call_id, "content": output})
    if request.system and not any(message["role"] == "system" for message in messages):
        messages.insert(0, {"role": "system", "content": request.system})
    return messages


def chat_input(request: LlmRequest) -> dict:
    payload = {"messages": chat_messages(request)}
    if request.tools:
        payload["tools"] = [{"type": "function", "function": tool} for tool in request.tools]
    return payload
