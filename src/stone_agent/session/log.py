"""只追加的会话日志。先校验和持久化，再发布到内存及观察者。"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import replace
from pathlib import Path
from threading import RLock
from typing import Any, Protocol

from stone_agent.messages import HistoryItem
from stone_agent.session.codec import event_from_json, event_to_json
from stone_agent.session.events import SessionEvent
from stone_agent.session.projection import (
    InboxProjectionState,
    SessionProjectionState,
    apply_inbox_event,
    apply_session_event,
)


SessionObserver = Callable[[SessionEvent], None]


class SessionWriter(Protocol):
    path: Path

    def write(self, event: SessionEvent) -> None: ...

    def close(self) -> None: ...


class SessionLog:
    """只追加的会话日志。写入事件时同步投影模型历史并通知观察者。"""

    def __init__(self, events: Iterable[SessionEvent] = (), *, writer: SessionWriter | None = None) -> None:
        self.events: list[SessionEvent] = []
        self._state = SessionProjectionState()
        self.inbox_state = InboxProjectionState()
        self._lock = RLock()
        self._writer = writer
        self._closed = False
        self._observers: list[SessionObserver] = []
        for event in events:
            expected = len(self.events) + 1
            if event.seq != expected:
                raise ValueError(f"session event seq mismatch: expected {expected}, got {event.seq}")
            apply_session_event(self._state, event)
            apply_inbox_event(self.inbox_state, event)
            self.events.append(event)

    @classmethod
    def from_events(cls, events: Iterable[SessionEvent]) -> SessionLog:
        return cls(events)

    def subscribe(self, observer: SessionObserver) -> Callable[[], None]:
        self._observers.append(observer)

        def unsubscribe() -> None:
            if observer in self._observers:
                self._observers.remove(observer)

        return unsubscribe

    @property
    def last_turn(self) -> int:
        return self._state.last_turn

    @property
    def system_committed(self) -> bool:
        return self._state.system_committed

    @property
    def max_id_serial(self) -> int:
        return self._state.max_id_serial

    @property
    def closed(self) -> bool:
        return self._closed

    def writes_to(self, path: Path) -> bool:
        return not self.closed and self._writer is not None and self._writer.path == path

    def close(self) -> None:
        with self._lock:
            if not self._closed:
                self._closed = True
                if self._writer is not None:
                    self._writer.close()

    def append(self, type: str, **data: Any) -> SessionEvent:
        with self._lock:
            if self.closed:
                raise RuntimeError("会话已关闭或只读，请重新打开会话")
            event = SessionEvent(seq=len(self.events) + 1, type=type, data=data)
            # 先计算本次变化，避免写失败时污染历史或队列，也无需复制整个历史。
            delta = replace(self._state, history=[])
            inbox = replace(self.inbox_state)
            apply_session_event(delta, event)
            apply_inbox_event(inbox, event)
            if self._writer is not None:
                try:
                    self._writer.write(event)
                except BaseException:
                    self.close()
                    raise
            self._state.history.extend(delta.history)
            delta.history = self._state.history
            self._state = delta
            self.inbox_state = inbox
            self.events.append(event)
            for observer in tuple(self._observers):
                observer(event)
            return event

    def derive_messages(self) -> list[HistoryItem]:
        """返回独立的历史列表。``assistant/attempt`` 和轮次边界事件不进入请求。"""
        return self._state.history.copy()

    def to_jsonl(self) -> str:
        return "\n".join(event_to_json(event) for event in self.events) + ("\n" if self.events else "")

    @classmethod
    def from_jsonl(cls, content: str) -> SessionLog:
        events = [event_from_json(line) for line in content.split("\n") if line.strip()]
        return cls(events)
