"""仅对模型请求退避。已知的永久错误和次数上限不允许由 Hook 放宽。"""

import math
from collections.abc import Callable
from dataclasses import dataclass, replace
from threading import TIMEOUT_MAX

from stone_agent.providers.base import ErrorKind, Finish

DEFAULT_MAX_RETRIES = 3
TRANSIENT_ERRORS = frozenset({"timeout", "connection", "rate_limit", "server"})


def http_error_kind(status: int) -> ErrorKind:
    """仅放行明确的瞬时错误，例如不把 501 当成可恢复的服务故障。"""
    if status == 408:
        return "timeout"
    if status == 429:
        return "rate_limit"
    if status in (500, 502, 503, 504):
        return "server"
    if status == 401:
        return "authentication"
    if status == 402:
        return "quota"
    if status == 403:
        return "permission"
    return "invalid_request"


def classify_failure(finish: Finish) -> Finish:
    """补全仅提供 HTTP 状态码的适配器，保留明确的永久故障分类。"""
    if finish.status_code is None:
        return finish
    if finish.error_kind != "unknown" and finish.error_kind not in TRANSIENT_ERRORS:
        return finish
    kind = http_error_kind(finish.status_code)
    return finish if kind == finish.error_kind else replace(finish, error_kind=kind)


def should_retry(failures: int, max_retries: int, decide: Callable[[], bool]) -> bool:
    """首次失败计为 1。超出预算时不触发错误处理 Hook。"""
    return 1 <= failures <= max_retries and decide()


@dataclass(frozen=True)
class RetryPolicy:
    """每步从首次失败重新计时。服务端要求的等待超出上限时放弃本次重试。"""

    initial_delay: float = 0.5
    max_delay: float = 30.0

    def __post_init__(self) -> None:
        if not 0 <= self.initial_delay <= self.max_delay <= TIMEOUT_MAX:
            raise ValueError("重试延迟必须满足 0 <= initial_delay <= max_delay 且在系统等待范围内")

    def next_delay(
        self,
        finish: Finish,
        failures: int,
        max_retries: int,
        decide: Callable[[bool], bool],
    ) -> float | None:
        """返回等待秒数，None 表示停止。旧适配器的未分类错误仍允许 Hook 显式批准。"""
        kind = classify_failure(finish).error_kind
        transient = kind in TRANSIENT_ERRORS
        if finish.kind != "error" or (not transient and kind != "unknown"):
            return None
        minimum = finish.retry_after if finish.retry_after is not None else 0.0
        if not 0 <= minimum <= self.max_delay:
            return None
        if not should_retry(failures, max_retries, lambda: decide(transient)):
            return None
        try:
            delay = math.ldexp(self.initial_delay, failures - 1)
        except OverflowError:
            delay = self.max_delay
        return max(min(delay, self.max_delay), minimum)
