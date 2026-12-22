"""兼容旧导入。新代码请使用 stone_agent.core.inbox。"""

from stone_agent.core.inbox import Inbox
from stone_agent.session.projection import (
    InboxProjectionState,
    InboxTarget,
    apply_inbox_event,
    fold_inbox_state,
)

__all__ = [
    "Inbox",
    "InboxProjectionState",
    "InboxTarget",
    "apply_inbox_event",
    "fold_inbox_state",
]
