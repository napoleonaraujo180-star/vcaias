"""Performance timing utilities."""

import functools
import time
from typing import Any, Callable

from vcaias.utils.logging import get_logger

logger = get_logger("timing")


def timed(func: Callable[..., Any]) -> Callable[..., Any]:
    """Decorator that logs the execution time of a function."""

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        start = time.perf_counter()
        result = func(*args, **kwargs)
        elapsed = time.perf_counter() - start
        logger.debug("%s completed in %.3fs", func.__qualname__, elapsed)
        return result

    @functools.wraps(func)
    async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
        start = time.perf_counter()
        result = await func(*args, **kwargs)
        elapsed = time.perf_counter() - start
        logger.debug("%s completed in %.3fs", func.__qualname__, elapsed)
        return result

    import asyncio

    if asyncio.iscoroutinefunction(func):
        return async_wrapper
    return wrapper
