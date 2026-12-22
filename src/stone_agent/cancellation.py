"""轮次内的协作式取消。调用方发出信号，运行循环负责收尾。"""

from dataclasses import dataclass


class Cancellation(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass
class CancelToken:
    reason: str | None = None
    discard_ids: frozenset[str] | None = None

    @property
    def aborted(self) -> bool:
        return self.reason is not None

    def raise_if_aborted(self) -> None:
        if self.reason is not None:
            raise Cancellation(self.reason)
