"""One owned lifecycle for direct CLI and queued worker execution."""
import asyncio
import logging
import traceback
from datetime import datetime, timezone
from ..domain.models import LeaseLost, StopRequested, CollectionSummary
from .collection_service import CollectionService
from ..ports.runs import RunExecutionStore

logger = logging.getLogger(__name__)


class RunExecutor:
    def __init__(self, repository: RunExecutionStore, connector_factory, heartbeat_interval=5):
        self.repository = repository
        self.connector_factory = connector_factory
        self.heartbeat_interval = heartbeat_interval

    async def collect(self, card_id=None):
        run = await self.repository.start_direct_run(card_id)
        return await self.execute(run)

    async def _heartbeat(self, lease, stopping):
        while True:
            await asyncio.sleep(self.heartbeat_interval)
            try:
                if not await self.repository.touch_run(lease):
                    raise LeaseLost(f'Владение запуском {lease.run_id} потеряно')
            except StopRequested:
                stopping.set()
            except LeaseLost:
                raise
            except Exception:
                logger.exception('Не удалось обновить heartbeat %s', lease.run_id)

    async def _work(self, run):
        if not run.targets_complete:
            raise ValueError('Состав целей запуска известен не полностью; повторите известные цели или создайте новый сбор')
        cards = await self.repository.cards_for_run(run.id)
        if len(cards) != run.total_count:
            raise ValueError('Одна или несколько целей запуска недоступны')
        connectors = await self.connector_factory(run)
        await CollectionService(self.repository, connectors).execute(run.lease, cards)
        finished = await self.repository.finish_run(run.lease)
        return CollectionSummary(finished.id, finished.status, finished.total_count,
                                 finished.success_count, finished.failure_count)

    async def execute(self, run):
        lease = run.lease
        stopping = asyncio.Event()
        work = asyncio.create_task(self._work(run))
        heartbeat = asyncio.create_task(self._heartbeat(lease, stopping))
        stop = asyncio.create_task(stopping.wait())
        try:
            done, _ = await asyncio.wait((work, heartbeat, stop), return_when=asyncio.FIRST_COMPLETED)
            if heartbeat in done:
                await heartbeat
            # A committed normal finish wins over a concurrent stop request.
            if work in done:
                return await work
            raise StopRequested()
        except StopRequested:
            if not work.done():
                work.cancel()
            # Keep heartbeating while connector sessions close. A failed teardown
            # must propagate to the normal failure path, never publish cancelled.
            outcome, = await asyncio.gather(work, return_exceptions=True)
            try:
                if isinstance(outcome, BaseException) and not isinstance(outcome, (asyncio.CancelledError, StopRequested)):
                    raise outcome
                if heartbeat.done():
                    await heartbeat
                finished = await self.repository.cancel_run(lease)
                return CollectionSummary(finished.id, finished.status, finished.total_count,
                                         finished.success_count, finished.failure_count)
            except LeaseLost:
                raise
            except BaseException as exc:
                await self._fail(lease, exc)
                raise
        except LeaseLost:
            raise
        except BaseException as exc:
            work.cancel()
            await asyncio.gather(work, return_exceptions=True)
            await self._fail(lease, exc)
            raise
        finally:
            # Do not cancel work twice during its asynchronous teardown.
            if not work.done():
                work.cancel()
            await asyncio.gather(work, return_exceptions=True)
            heartbeat.cancel()
            stop.cancel()
            await asyncio.gather(heartbeat, stop, return_exceptions=True)

    async def _fail(self, lease, exc):
        try:
            await self.repository.fail_run(lease, {'cardId': None, 'marketplace': None, 'externalId': None,
                'at': datetime.now(timezone.utc).isoformat(), 'type': type(exc).__name__,
                'message': str(exc), 'traceback': ''.join(traceback.format_exception(exc))})
        except LeaseLost:
            pass
