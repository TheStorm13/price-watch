"""Bounded productData requests in a single, owned AliExpress storefront page.

The dispatch policy is local: it is not a published AliExpress rate limit.
"""

from __future__ import annotations

import asyncio
import logging
import math
from contextlib import suppress
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlencode, urlsplit
from uuid import uuid4

from playwright.async_api import Error as PlaywrightError

from ...domain.errors import MarketplaceSchemaChanged, MarketplaceUnavailable, RateLimited, SessionUnavailable
from .identity import AliExpressRef
from ...application.request_pool import RequestPool
from ...domain.errors import UnsafeBrowserTeardown
from ...application.collection_policy import MAX_IN_FLIGHT_REQUESTS


logger = logging.getLogger(__name__)
PROBE_INTERVAL = 2.0
PROBE_TIMEOUT = 2.0
HOME_URL = "https://aliexpress.ru/"
API_PATH = "/aer-jsonapi/v1/bx/pdp/web/productData"

# The timer covers both headers and the body. Cancellation waits for fetch to
# settle before Python releases the slot; neighboring controllers are untouched.
FETCH_SCRIPT = """async ({url, id, timeoutMs}) => {
    const registry = globalThis.__priceWatchRequests ??= new Map();
    const controller = new AbortController();
    let finished;
    const done = new Promise(resolve => { finished = resolve; });
    registry.set(id, {controller, done});
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
        const response = await fetch(url, {
            method: 'GET', credentials: 'include', signal: controller.signal,
            headers: {'accept': 'application/json, text/plain, */*'}
        });
        return {status: response.status, contentType: response.headers.get('content-type') || '',
            retryAfter: response.headers.get('retry-after'), url: response.url,
            redirected: response.redirected, text: await response.text()};
    } catch (_) {
        return {error: controller.signal.aborted ? 'timeout' : 'network'};
    } finally {
        clearTimeout(timer);
        registry.delete(id);
        finished();
    }
}"""

ABORT_SCRIPT = """async (id) => {
    const request = globalThis.__priceWatchRequests?.get(id);
    if (request) { request.controller.abort(); await request.done; }
}"""


def retry_after_seconds(value, *, now=None, fallback=1.0):
    """Accept delta-seconds or an HTTP date; never treat NaN as a deadline."""
    if not isinstance(value, str):
        return fallback
    value = value.strip()
    if value.isascii() and value.isdigit():
        try:
            seconds = float(value)
            return seconds if math.isfinite(seconds) else float("inf")
        except ValueError:
            return float("inf")
    try:
        date = parsedate_to_datetime(value)
        if date.tzinfo is None:
            return fallback
        return max(0.0, (date - (now or datetime.now(timezone.utc))).total_seconds())
    except (ValueError, TypeError, OverflowError):
        return fallback


class AliExpressJsonTransport:
    """Bounded HTTP operations without scheduled request pacing."""

    def __init__(self, context, prepare_page, *, max_in_flight_requests=MAX_IN_FLIGHT_REQUESTS,
                 request_timeout=30, max_attempts=3, max_retry_wait=30):
        self.pool = RequestPool(max_in_flight_requests)
        if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or max_attempts < 1:
            raise ValueError('max_attempts должен быть положительным целым')
        for name, value in (("request_timeout", request_timeout), ("max_retry_wait", max_retry_wait)):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                raise ValueError(f"{name} должен быть конечным положительным числом")
        self.context = context
        self.prepare_page = prepare_page
        self.request_timeout = request_timeout
        self.max_attempts = max_attempts
        self.max_retry_wait = max_retry_wait
        self.page = None
        self._bootstrap = None
        self._recovery = None
        self._generation = 0
        self._condition = asyncio.Condition()
        self._active = 0
        self._cooldown = 0.0
        self._failure = None
        self._closed = False
        self._owners = set()
        self._probe = None
        self._shutdown = None

    async def _start(self):
        try:
            self.page = await self.context.new_page()
            await self.prepare_page(self.page)
        except BaseException as exc:
            if self.page is not None:
                with suppress(PlaywrightError):
                    await self.page.close()
                self.page = None
            if isinstance(exc, (PlaywrightError, TimeoutError)):
                raise MarketplaceUnavailable("Не удалось открыть сессию AliExpress") from exc
            raise

    async def fetch(self, article):
        owner = asyncio.current_task()
        self._owners.add(owner)
        try:
            if self._closed:
                raise SessionUnavailable("Сеанс AliExpress закрыт")
            if (self._bootstrap is not None and self._bootstrap.done()
                    and not self._bootstrap.cancelled()
                    and type(self._bootstrap.exception()) is MarketplaceUnavailable):
                # A later application attempt may retry temporary preparation.
                # Existing waiters still observe their original failed task.
                self._bootstrap = None
            if self._bootstrap is None:
                self._bootstrap = asyncio.create_task(self._start())
                self._bootstrap.add_done_callback(self._retrieve_exception)
            await asyncio.shield(self._bootstrap)
            ref = AliExpressRef.parse(article)
            params = dict(productId=ref.product_id, sourceId="0")
            if ref.sku_id is not None:
                params["sku_id"] = ref.sku_id
            url = HOME_URL.rstrip("/") + API_PATH + "?" + urlencode(params)
            for attempt in range(self.max_attempts):
                result, generation = await self._attempt(url)
                recovering = self._needs_recovery(result)
                if recovering:
                    await self._join_recovery(generation)
                    error = self._access_error()
                else:
                    error = self._response_error(result)
                    if error is None:
                        return self._response_text(result)
                if attempt + 1 == self.max_attempts:
                    raise error
                if result.get("status") == 429 or recovering:
                    # The gate rechecks the shared deadline on every dispatch.
                    continue
                await asyncio.sleep(min(0.5 * 2 ** attempt, self.max_retry_wait))
            raise AssertionError("unreachable")
        finally:
            self._owners.discard(owner)

    def _response_error(self, result):
        """Return a retryable error, or raise immediately for a permanent one."""
        if result.get("error"):
            message = "Таймаут запроса AliExpress" if result["error"] == "timeout" else "Сетевая ошибка запроса AliExpress"
            return MarketplaceUnavailable(message)
        status = result.get("status")
        if status == 429:
            remaining = max(0, self._cooldown - asyncio.get_running_loop().time())
            return RateLimited("AliExpress ограничил частоту запросов", retry_after=remaining, retry_allowed=remaining <= self.max_retry_wait)
        if isinstance(status, int) and 500 <= status < 600:
            return MarketplaceUnavailable(f"AliExpress временно недоступен (HTTP {status})")
        if status != 200:
            raise MarketplaceUnavailable(f"AliExpress вернул неожиданный HTTP-статус {status}")
        return None

    @staticmethod
    def _response_text(result):
        content_type = result.get("contentType", "").lower().split(";", 1)[0].strip()
        if content_type != "application/json" and not content_type.endswith("+json"):
            raise MarketplaceSchemaChanged("AliExpress вернул неожиданный тип ответа вместо JSON")
        return result.get("text")

    @staticmethod
    def _access_error():
        return SessionUnavailable(
            "AliExpress отклонил доступ после восстановления сессии. "
            "Откройте Chrome, проверьте доступ к AliExpress и повторите сбор."
        )

    async def _reserve(self):
        while True:
            async with self._condition:
                while True:
                    if self._closed:
                        raise SessionUnavailable("Сеанс AliExpress закрыт")
                    if self._failure:
                        raise self._failure
                    remaining = max(0.0, self._cooldown - asyncio.get_running_loop().time())
                    if remaining > self.max_retry_wait:
                        raise RateLimited("AliExpress требует длительную паузу перед запросами", retry_after=remaining, retry_allowed=remaining <= self.max_retry_wait)
                    if self._recovery is not None and not self._recovery.done():
                        await self._condition.wait()
                    elif remaining:
                        with suppress(TimeoutError):
                            await asyncio.wait_for(self._condition.wait(), timeout=remaining)
                    else:
                        break
            await self.pool.acquire()
            # No await between this recheck and dispatch: a new cooldown or
            # recovery while queued must return the permit before waiting.
            if (self._closed or self._failure or self._cooldown > asyncio.get_running_loop().time()
                    or self._recovery is not None and not self._recovery.done()):
                self.pool.release()
                continue
            self._active += 1
            return self._generation

    async def _attempt(self, url):
        generation = await self._reserve()
        result = None
        try:
            result = await self._evaluate(url)
            return result, generation
        finally:
            async with self._condition:
                if result is not None:
                    if result.get("status") == 429:
                        wait = retry_after_seconds(result.get("retryAfter"))
                        self._cooldown = max(self._cooldown, asyncio.get_running_loop().time() + wait)
                    if self._needs_recovery(result) and self._generation == generation and self._recovery is None:
                        # Pause atomically, before releasing the failing slot.
                        self._recovery = asyncio.create_task(self._recover())
                        self._recovery.add_done_callback(self._retrieve_exception)
                    elif self._needs_recovery(result) and generation > 0:
                        self._failure = self._access_error()
                self._active -= 1
                self.pool.release()
                self._condition.notify_all()

    @staticmethod
    def _needs_recovery(result):
        status = result.get("status")
        if status in (401, 403):
            return True
        text = result.get("text", "")
        html = "text/html" in result.get("contentType", "").lower() or text.lstrip().startswith("<")
        if status in (200, 429) and (html or "_____tmd_____" in text or '"rgv587_flag"' in text):
            return True
        if status == 200:
            final = urlsplit(result.get("url", ""))
            return final.scheme != "https" or final.netloc != "aliexpress.ru" or final.path != API_PATH
        return False

    async def _recover(self):
        try:
            async with self._condition:
                await self._condition.wait_for(lambda: self._active == 0)
            await self.prepare_page(self.page)
            self._generation += 1
        except (PlaywrightError, TimeoutError) as exc:
            self._failure = SessionUnavailable("Не удалось восстановить сессию AliExpress")
            raise self._failure from exc
        except Exception as exc:
            self._failure = exc
            raise
        finally:
            async with self._condition:
                self._condition.notify_all()

    async def _join_recovery(self, generation):
        if self._recovery is not None:
            await asyncio.shield(self._recovery)
        if self._generation <= generation:
            raise MarketplaceUnavailable("AliExpress отклонил доступ. Откройте Chrome, проверьте доступ к AliExpress и повторите сбор.")

    async def _check_renderer(self):
        # A slow HTTP response still allows the page to execute JavaScript.
        started = asyncio.get_running_loop().time()
        for _ in range(2):
            try:
                await asyncio.wait_for(self.page.evaluate('true'), PROBE_TIMEOUT)
                return True
            except (PlaywrightError, TimeoutError):
                continue
        logger.warning('Вкладка AliExpress не отвечает probe_ms=%.0f',
                       (asyncio.get_running_loop().time() - started) * 1000)
        return False

    async def _close_unresponsive_page(self):
        try:
            await asyncio.wait_for(self.page.close(), timeout=2)
        except (PlaywrightError, TimeoutError) as exc:
            self._failure = UnsafeBrowserTeardown("Не подтверждена остановка I/O браузера")
            raise self._failure from exc

    async def _stop_unresponsive_page(self):
        if self._shutdown is None:
            self._failure = SessionUnavailable("Страница AliExpress не отвечает; повторите сбор")
            self._shutdown = asyncio.create_task(self._close_unresponsive_page())
        await asyncio.shield(self._shutdown)

    async def _wait_evaluation(self, evaluation):
        async with asyncio.timeout(self.request_timeout + 2):
            while True:
                done, _ = await asyncio.wait([evaluation], timeout=PROBE_INTERVAL)
                if done:
                    return evaluation.result()
                if self._probe is None or self._probe.done():
                    self._probe = asyncio.create_task(self._check_renderer())
                probe = self._probe
                done, _ = await asyncio.wait([evaluation, probe], return_when=asyncio.FIRST_COMPLETED)
                if evaluation in done:
                    return evaluation.result()
                if not probe.result():
                    break
        await self._stop_unresponsive_page()
        raise self._failure

    async def _evaluate(self, url):
        request_id = uuid4().hex
        evaluation = asyncio.create_task(self.page.evaluate(FETCH_SCRIPT, {
            "url": url, "id": request_id, "timeoutMs": self.request_timeout * 1000,
        }))
        try:
            result = await self._wait_evaluation(evaluation)
            if not isinstance(result, dict):
                raise MarketplaceSchemaChanged("Некорректный результат браузерного запроса AliExpress")
            return result
        except (asyncio.CancelledError, TimeoutError):
            try:
                await asyncio.wait_for(self.page.evaluate(ABORT_SCRIPT, request_id), timeout=2)
            except (PlaywrightError, TimeoutError):
                await self._stop_unresponsive_page()
            if asyncio.current_task().cancelling():
                raise
            if self._failure:
                raise self._failure
            return {"error": "timeout"}
        except PlaywrightError:
            if self._failure:
                raise self._failure
            return {"error": "network"}
        finally:
            if not evaluation.done():
                evaluation.cancel()
            await asyncio.gather(evaluation, return_exceptions=True)

    @staticmethod
    def _retrieve_exception(task):
        if not task.cancelled():
            task.exception()

    async def close(self):
        async with self._condition:
            if self._closed:
                return
            self._closed = True
            self._condition.notify_all()
        tasks = set(self._owners)
        tasks.discard(asyncio.current_task())
        tasks.update(task for task in (self._bootstrap, self._recovery, self._probe) if task is not None)
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if self._shutdown is not None:
            await self._shutdown
        elif self.page is not None:
            with suppress(PlaywrightError):
                await self.page.close()
