"""会话事件。统一 v1 逐条消息和 v2 批量输入的读取方式。"""

from dataclasses import dataclass, field
from typing import Any

from stone_agent.messages import UserMessage


@dataclass(frozen=True)
class SessionEvent:
    seq: int
    type: str
    data: dict[str, Any] = field(default_factory=dict)

    @property
    def input_messages(self) -> tuple[UserMessage, ...]:
        """统一读取旧版逐条消息和新版批量提交的模型输入。"""
        if self.type == "user/message":
            return (self.data["message"],)
        if self.type == "step/input-committed":
            return self.data["messages"]
        return ()
