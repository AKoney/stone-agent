"""扩展点。

瀑布事件的监听器必须调用 ``next()``，否则后面的监听器和默认实现都不会运行。
串行事件没有 ``next()``，按注册顺序各跑一遍。``agent/turn-stopping`` 用串行事件：
监听器可以往 ``next-step`` 塞入新输入，从而让即将结束的轮次再开一步。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Generic, TypeVar

Payload = TypeVar("Payload")
Result = TypeVar("Result")

Next = Callable[[], Result]
WaterfallListener = Callable[[Payload, Next[Result]], Result]
SerialListener = Callable[[Payload], None]


class Waterfall(Generic[Payload, Result]):
    def __init__(self) -> None:
        self._listeners: list[WaterfallListener[Payload, Result]] = []

    def use(self, listener: WaterfallListener[Payload, Result]) -> None:
        self._listeners.append(listener)

    def dispatch(self, payload: Payload, fallback: Callable[[], Result]) -> Result:
        listeners = tuple(self._listeners)

        def call(index: int) -> Result:
            if index >= len(listeners):
                return fallback()
            return listeners[index](payload, lambda: call(index + 1))

        return call(0)


class Serial(Generic[Payload]):
    def __init__(self) -> None:
        self._listeners: list[SerialListener[Payload]] = []

    def use(self, listener: SerialListener[Payload]) -> None:
        self._listeners.append(listener)

    def dispatch(self, payload: Payload) -> None:
        for listener in tuple(self._listeners):
            listener(payload)
