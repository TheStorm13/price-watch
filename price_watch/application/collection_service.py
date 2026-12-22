"""Fetch concurrently; persist each target's result atomically under its lease."""
import asyncio
import logging
import traceback
from time import monotonic
import sys
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import datetime, timezone
from marketplace_connector.domain.errors import ArticleNotFound, ProductNotFound, UnsafeBrowserTeardown
from marketplace_connector.domain.models import Availability, ProductRef, MarketplaceCard
from marketplace_connector.application.product_service import ProductService
from ..domain.models import LeaseLost
from ..ports.runs import RunExecutionStore

logger = logging.getLogger(__name__)
MARKETPLACE_ORDER = ('ozon', 'wildberries', 'yandex-market', 'aliexpress')


async def _cleanup(awaitable):
    """A supervisor cancellation must not interrupt cleanup already in progress."""
    task = asyncio.ensure_future(awaitable)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await task
        raise


async def _settle_fetches(tasks):
    outcomes = await asyncio.gather(*tasks, return_exceptions=True)
    for outcome in outcomes:
        if isinstance(outcome, UnsafeBrowserTeardown):
            raise outcome


@asynccontextmanager
async def _session(manager):
    await manager.__aenter__()
    try:
        yield
    except BaseException:
        if not await _cleanup(manager.__aexit__(*sys.exc_info())):
            raise
    else:
        await _cleanup(manager.__aexit__(None, None, None))


def _log_stage_end(run_id, marketplace, started):
    logger.info('Завершён этап run=%s marketplace=%s duration_ms=%.0f',
                run_id, marketplace, (monotonic() - started) * 1000)


class CollectionService:
    def __init__(self, repository: RunExecutionStore, connectors):
        self._repository = repository
        self._connectors = connectors

    async def execute(self, lease, cards):
        if not cards:
            return
        async with _session(self._connectors.run_session()):
            products = ProductService(self._connectors)

            async def fetch(card):
                try:
                    snapshot = await products.get_product(card.ref.marketplace, card.ref.external_id)
                except UnsafeBrowserTeardown:
                    raise
                except ProductNotFound as exc:
                    availability = Availability.NOT_FOUND if isinstance(exc, ArticleNotFound) else Availability.OUT_OF_STOCK
                    snapshot = MarketplaceCard(ref=ProductRef(card.ref.marketplace, card.ref.external_id),
                        title=card.title if card.title and card.title.strip() else f'Товар {card.ref.external_id}',
                        url=card.url or '', availability=availability,
                        collected_at=datetime.now(timezone.utc))
                except Exception as exc:
                    return card, None, exc, traceback.format_exc()
                return card, snapshot, None, None

            async def batch(cards):
                tasks = [asyncio.create_task(fetch(card)) for card in cards]
                try:
                    for completed in asyncio.as_completed(tasks):
                        card, snapshot, error, diagnostic = await completed
                        try:
                            if error is not None:
                                raise error
                            await self._repository.save_result(lease, card, snapshot)
                        except (LeaseLost, UnsafeBrowserTeardown):
                            raise
                        except Exception as exc:
                            await self._repository.record_card_error(lease, card, {
                                'cardId': card.id, 'variantId': card.variant_id, 'marketplace': card.ref.marketplace, 'externalId': card.ref.external_id,
                                'at': datetime.now(timezone.utc).isoformat(), 'type': type(exc).__name__,
                                'message': str(exc), 'traceback': diagnostic or traceback.format_exc()})
                            logger.error('Не удалось обновить карточку %s: %s', card.id, exc)
                finally:
                    for task in tasks:
                        task.cancel()
                    await _cleanup(_settle_fetches(tasks))

            failed_stages = set()
            while cards:
                order = sorted({card.ref.marketplace for card in cards},
                    key=lambda m: (MARKETPLACE_ORDER.index(m) if m in MARKETPLACE_ORDER else len(MARKETPLACE_ORDER), m))
                for marketplace in order:
                    group = [card for card in cards if card.ref.marketplace == marketplace]
                    if marketplace in failed_stages:
                        continue
                    await self._repository.set_run_current(lease, group[0])
                    async with AsyncExitStack() as stage:
                        stage.callback(_log_stage_end, lease.run_id, marketplace, monotonic())
                        logger.info('Начат этап run=%s marketplace=%s targets=%d', lease.run_id, marketplace, len(group))
                        try:
                            await stage.enter_async_context(_session(self._connectors.get(marketplace).collection_session()))
                        except (LeaseLost, UnsafeBrowserTeardown):
                            raise
                        except Exception as exc:
                            failed_stages.add(marketplace)
                            for card in group:
                                await self._repository.record_card_error(lease, card, {
                                    'cardId': card.id, 'variantId': card.variant_id,
                                    'marketplace': marketplace, 'externalId': card.ref.external_id,
                                    'at': datetime.now(timezone.utc).isoformat(),
                                    'type': type(exc).__name__, 'message': str(exc),
                                    'traceback': traceback.format_exc()})
                            continue
                        while group:
                            await batch(group)
                            cards = await self._repository.cards_for_run(lease.run_id, pending_only=True)
                            group = [card for card in cards if card.ref.marketplace == marketplace]
                cards = await self._repository.cards_for_run(lease.run_id, pending_only=True)
                cards = [card for card in cards if card.ref.marketplace not in failed_stages]
