"""会话协议、投影和日志。文件存储按需从 session.storage 导入。"""

from stone_agent.session.codec import decode_event, encode_event, event_from_json, event_to_json
from stone_agent.session.events import SessionEvent
from stone_agent.session.log import SessionLog, SessionObserver, SessionWriter
from stone_agent.session.projection import SessionProjectionState, apply_session_event, fold_session_state

__all__ = [
    "decode_event",
    "encode_event",
    "event_from_json",
    "event_to_json",
    "SessionEvent",
    "SessionLog",
    "SessionObserver",
    "SessionWriter",
    "SessionProjectionState",
    "apply_session_event",
    "fold_session_state",
]
