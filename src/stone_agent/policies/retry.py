"""控制请求重试次数，具体错误能否重试由 request_error Hook 决定。"""

from collections.abc import Callable

DEFAULT_MAX_RETRIES = 3


def should_retry(failures: int, max_retries: int, decide: Callable[[], bool]) -> bool:
    """首次失败计为 1。超出预算时不触发错误处理 Hook。"""
    return failures <= max_retries and decide()
