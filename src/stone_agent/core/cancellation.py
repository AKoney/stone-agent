"""轮次内的协作式取消。调用方发出信号，运行循环负责收尾。"""

from dataclasses import dataclass, field
from threading import Event


class Cancellation(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass
class CancelToken:
    reason: str | None = None
    discard_ids: frozenset[str] | None = None
    _signal: Event = field(default_factory=Event, init=False, repr=False, compare=False)

    @property
    def aborted(self) -> bool:
        return self.reason is not None

    def abort(self, reason: str) -> None:
        self.reason = reason
        self._signal.set()

    def wait(self, seconds: float) -> None:
        """等待重试，取消信号到达时立即唤醒。"""
        self.raise_if_aborted()
        self._signal.wait(seconds)
        self.raise_if_aborted()

    def raise_if_aborted(self) -> None:
        if self.reason is not None:
            raise Cancellation(self.reason)
