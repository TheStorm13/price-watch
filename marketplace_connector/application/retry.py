"""One application-level retry, outside each connector's transport attempts."""
from asyncio import sleep
import logging
import math
from time import monotonic
from collections.abc import Awaitable, Callable
from typing import TypeVar

from ..domain.errors import (
    AgeConfirmationRequired, ProductNotFound, RateLimited, SessionUnavailable,
    UnsafeBrowserTeardown, UnsupportedStorefront,
)

logger = logging.getLogger(__name__)
T = TypeVar('T')
MAX_RETRY_WAIT = 30.0


async def fetch_with_retry(fetch: Callable[[], Awaitable[T]], *, marketplace: str = 'unknown') -> T:
    async def attempt(number):
        started = monotonic()
        try:
            return await fetch()
        finally:
            logger.info('Запрос товара marketplace=%s attempt=%d duration_ms=%.0f',
                        marketplace, number, (monotonic() - started) * 1000)

    try:
        return await attempt(1)
    except (AgeConfirmationRequired, ProductNotFound, SessionUnavailable, UnsafeBrowserTeardown, UnsupportedStorefront):
        raise
    except Exception as first:
        delay = 1.0
        if isinstance(first, RateLimited):
            wait = first.retry_after
            if not first.retry_allowed or (wait is not None and wait > MAX_RETRY_WAIT):
                raise
            if wait is not None and not math.isnan(wait):
                delay = max(delay, wait)
        logger.warning('Повтор запроса marketplace=%s reason=%s delay_s=%s',
                       marketplace, type(first).__name__, delay)
        await sleep(delay)
        try:
            return await attempt(2)
        except Exception as final:
            if final is first:
                raise
            raise final from first
