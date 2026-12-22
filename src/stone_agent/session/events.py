"""会话事件和已提交的模型输入。"""

from dataclasses import dataclass, field
from typing import Any

from stone_agent.messages import HistoryItem, UserMessage


@dataclass(frozen=True)
class SessionEvent:
    seq: int
    type: str
    data: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.type == "user/message":
            raise ValueError("输入必须通过 step/input-committed 整批提交")

    @property
    def input_messages(self) -> tuple[UserMessage, ...]:
        if self.type == "step/input-committed":
            return self.data["messages"]
        return ()

    @property
    def history_items(self) -> tuple[HistoryItem, ...]:
        """实时投影、回放与压缩来源共用相同的事件映射。"""
        if self.type in ("system/message", "assistant/message"):
            return (self.data["message"],)
        if self.type == "tool/result":
            return ((self.data["call_id"], self.data["name"], self.data["output"]),)
        return self.input_messages
