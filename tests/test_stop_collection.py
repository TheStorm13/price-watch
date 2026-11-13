"""User stop preserves committed observations and waits for owned cleanup."""
import asyncio
from contextlib import asynccontextmanager
from dataclasses import replace
import os
import unittest
from unittest.mock import patch
from datetime import datetime
from sqlalchemy import text
from marketplace_connector import ConnectorRegistry
from marketplace_connector.domain.errors import UnsafeBrowserTeardown
from price_watch.application.run_executor import RunExecutor
from price_watch.domain.models import StopRequested, LeaseLost
from tests.test_collection_service import FakeRepository, Connector, card
from tests import test_product_variants as support


class StoppableRepository(FakeRepository):
    def __init__(self):
        super().__init__([card(1)])
        self.beats = 0

    async def touch_run(self, lease):
        self.beats += 1
        if self.lost:
            return False
        if self.run.status == 'stopping':
            raise StopRequested()
        return True

    async def cancel_run(self, lease):
        assert self.run.status == 'stopping'
        self.run = replace(self.run, status='cancelled')
        return self.run


class StopExecutorTests(unittest.IsolatedAsyncioTestCase):
    async def test_stop_waits_for_cleanup_and_keeps_heartbeat_without_target_failure(self):
        for mode in ['http', 'retry', 'challenge']:
            with self.subTest(mode=mode):
                repo = StoppableRepository()
                entered, cleaning, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
                calls = []
                class Waiting(Connector):
                    @asynccontextmanager
                    async def collection_session(self):
                        try:
                            yield
                        finally:
                            cleaning.set()
                            await release.wait()
                            self.closes += 1
                    async def get_product(self, external_id):
                        calls.append(external_id)
                        if mode == 'retry':
                            raise RuntimeError('retryable HTTP failure')
                        entered.set()
                        if mode == 'challenge':
                            from price_watch.worker.challenge import DatabaseChallengeHandler
                            async def set_waiting(*args, **kwargs):
                                repo.run = replace(repo.run, status='waiting_for_user')
                            async def get_status(*args): return repo.run.status
                            repo.set_run_waiting, repo.get_owned_status = set_waiting, get_status
                            await DatabaseChallengeHandler(repo, repo.run.lease, .001).handle_async('ozon', 'check')
                        else:
                            await asyncio.Event().wait()
                async def retry_wait(seconds):
                    entered.set()
                    await asyncio.Event().wait()
                connector = Waiting()
                async def factory(run): return ConnectorRegistry([connector])
                with patch('marketplace_connector.application.retry.sleep', side_effect=retry_wait):
                    task = asyncio.create_task(RunExecutor(repo, factory, .001).collect())
                    try:
                        await asyncio.wait_for(entered.wait(), 2)
                        repo.run = replace(repo.run, status='stopping')
                        await asyncio.wait_for(cleaning.wait(), 2)
                        beats = repo.beats
                        for _ in range(100):
                            if repo.beats > beats + 2: break
                            await asyncio.sleep(.001)
                        self.assertGreater(repo.beats, beats + 2)
                        self.assertFalse(task.done())
                        self.assertEqual(repo.run.status, 'stopping')
                        release.set()
                        result = await asyncio.wait_for(task, 2)
                    finally:
                        release.set()
                        if not task.done(): task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
                self.assertEqual(result.status, 'cancelled')
                self.assertEqual(connector.closes, 1)
                self.assertEqual(calls, ['1'])
                self.assertEqual(repo.errors, [])
                self.assertEqual(repo.saved, [])

    async def test_cleanup_failure_becomes_failed_instead_of_cancelled(self):
        repo = StoppableRepository()
        entered = asyncio.Event()
        class Broken(Connector):
            @asynccontextmanager
            async def collection_session(self):
                try: yield
                finally: raise UnsafeBrowserTeardown('browser still running')
            async def get_product(self, external_id):
                entered.set()
                await asyncio.Event().wait()
        async def factory(run): return ConnectorRegistry([Broken()])
        task = asyncio.create_task(RunExecutor(repo, factory, .001).collect())
        await asyncio.wait_for(entered.wait(), 2)
        repo.run = replace(repo.run, status='stopping')
        with self.assertRaises(UnsafeBrowserTeardown): await asyncio.wait_for(task, 2)
        self.assertEqual(repo.run.status, 'failed')
        self.assertEqual(repo.errors[0]['type'], 'UnsafeBrowserTeardown')

    async def test_unsafe_fetch_teardown_is_not_hidden_by_batch_cancellation(self):
        repo = StoppableRepository()
        entered = asyncio.Event()
        class Broken(Connector):
            async def get_product(self, external_id):
                entered.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    raise UnsafeBrowserTeardown('request did not stop safely')
        async def factory(run): return ConnectorRegistry([Broken()])
        task = asyncio.create_task(RunExecutor(repo, factory, .001).collect())
        await asyncio.wait_for(entered.wait(), 2)
        repo.run = replace(repo.run, status='stopping')
        with self.assertRaises(UnsafeBrowserTeardown): await asyncio.wait_for(task, 2)
        self.assertEqual(repo.run.status, 'failed')
        self.assertEqual(repo.errors[0]['type'], 'UnsafeBrowserTeardown')

    async def test_stop_from_write_cannot_be_interrupted_during_session_cleanup(self):
        repo = StoppableRepository()
        cleaning, release = asyncio.Event(), asyncio.Event()
        async def save(*args):
            repo.run = replace(repo.run, status='stopping')
            raise StopRequested()
        repo.save_result = save
        class Waiting(Connector):
            @asynccontextmanager
            async def collection_session(self):
                try: yield
                finally:
                    cleaning.set()
                    await release.wait()
                    self.closes += 1
        connector = Waiting()
        async def factory(run): return ConnectorRegistry([connector])
        task = asyncio.create_task(RunExecutor(repo, factory, .005).collect())
        try:
            await asyncio.wait_for(cleaning.wait(), 2)
            while repo.beats < 3: await asyncio.sleep(.005)
            self.assertFalse(task.done())
            release.set()
            self.assertEqual((await asyncio.wait_for(task, 2)).status, 'cancelled')
            self.assertEqual(connector.closes, 1)
            self.assertEqual(repo.errors, [])
        finally:
            release.set()
            if not task.done(): task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@unittest.skipUnless(os.environ.get('TEST_DATABASE_URL'), 'requires disposable TEST_DATABASE_URL')
class StopRepositoryTests(unittest.IsolatedAsyncioTestCase):
    executor = support.ProductVariantTests.executor
    asyncSetUp = support.ProductVariantTests.asyncSetUp
    asyncTearDown = support.ProductVariantTests.asyncTearDown

    async def add(self):
        response = await self.client.post('/api/cards', json={'marketplace': 'wildberries', 'externalId': '123:10'})
        self.assertEqual(response.status_code, 201)
        return response.json()['id']

    async def test_queued_stop_is_idempotent_unclaimable_and_retryable(self):
        await self.add()
        missing = await self.client.post('/api/runs/9999/stop')
        self.assertEqual((missing.status_code, missing.json()['error']['code']), (404, 'run_not_found'))
        run = await self.stores.runs.create_queued_run(discover_all=True)
        stopped = await self.client.post(f'/api/runs/{run.id}/stop')
        self.assertEqual(stopped.status_code, 200, stopped.text)
        self.assertEqual((stopped.json()['status'], stopped.json()['retryableCount']), ('cancelled', 1))
        repeated = (await self.client.post(f'/api/runs/{run.id}/stop')).json()
        self.assertEqual(repeated['status'], 'cancelled')
        self.assertEqual(datetime.fromisoformat(repeated['finishedAt']), datetime.fromisoformat(stopped.json()['finishedAt']))
        self.assertIsNone(await self.stores.runs.claim_next_run())
        retry = await self.client.post(f'/api/runs/{run.id}/retry')
        self.assertEqual(retry.status_code, 202, retry.text)
        self.assertEqual((await self.client.post(f'/api/runs/{run.id}/retry')).status_code, 409)
        async with self.db.session() as s:
            self.assertTrue(await s.scalar(text('SELECT discover_all FROM collection_runs WHERE id=:id'), {'id': retry.json()['id']}))

    async def test_committed_result_survives_stop_late_writes_fail_and_retry_is_exact(self):
        card_id = await self.add()
        # Discover a second, untracked variant first.
        await self.executor(support.VariantConnector()).collect(card_id)
        run = await self.stores.runs.create_queued_run(discover_all=True)
        run = await self.stores.runs.claim_next_run()
        targets = await self.stores.runs.cards_for_run(run.id)
        self.assertEqual(len(targets), 2)
        connector = support.VariantConnector()
        await self.stores.runs.save_result(run.lease, targets[0], await connector.get_product('123:10'))
        async with self.db.session() as s:
            before_history = (await s.execute(text('SELECT id, variant_id, price, snapshot FROM price_history ORDER BY id'))).all()
            before_variants = (await s.execute(text('SELECT id, tracking_enabled FROM card_variants ORDER BY id'))).all()
            primary = await s.scalar(text('SELECT primary_variant_id FROM marketplace_cards WHERE id=:id'), {'id': card_id})
        response = await self.client.post(f'/api/runs/{run.id}/stop')
        self.assertEqual(response.json()['status'], 'stopping')
        with self.assertRaises(StopRequested): await self.stores.runs.touch_run(run.lease)
        self.assertEqual(await self.stores.runs.get_owned_status(run.lease), 'stopping')
        late = await connector.get_product('123:20')
        for operation in [self.stores.runs.save_result(run.lease, targets[1], late),
                          self.stores.runs.record_card_error(run.lease, targets[1], {'message': 'late'}),
                          self.stores.runs.set_run_current(run.lease, targets[1]),
                          self.stores.runs.set_run_waiting(run.lease, 'check', 'late'),
                          self.stores.runs.finish_run(run.lease)]:
            with self.assertRaises(StopRequested): await operation
        self.assertEqual((await self.client.post(f'/api/runs/{run.id}/continue')).status_code, 409)
        self.assertEqual((await self.client.post(f'/api/runs/{run.id}/retry')).status_code, 409)
        from price_watch.domain.errors import CardInActiveRun, ImportDuringRun
        with self.assertRaises(CardInActiveRun): await self.stores.cards.delete_card(card_id)
        with self.assertRaises(ImportDuringRun): await self.stores.transfer.import_cards([])
        self.assertIsNone(await self.stores.runs.create_due_run())
        from price_watch.domain.models import RunLease
        with self.assertRaises(LeaseLost): await self.stores.runs.cancel_run(RunLease(run.id, 'wrong'))
        await self.stores.runs.cancel_run(run.lease)
        self.assertIsNone(await self.stores.runs.create_due_run())
        stopped = (await self.client.get(f'/api/runs/{run.id}')).json()
        self.assertEqual((stopped['status'], stopped['successCount'], stopped['failureCount'], stopped['retryableCount']), ('cancelled', 1, 0, 1))
        async with self.db.session() as s:
            self.assertEqual((await s.execute(text('SELECT id, variant_id, price, snapshot FROM price_history ORDER BY id'))).all(), before_history)
            self.assertEqual((await s.execute(text('SELECT id, tracking_enabled FROM card_variants ORDER BY id'))).all(), before_variants)
            self.assertEqual(await s.scalar(text('SELECT primary_variant_id FROM marketplace_cards WHERE id=:id'), {'id': card_id}), primary)
        retry = await self.stores.runs.create_retry_run(run.id)
        self.assertEqual([c.variant_id for c in await self.stores.runs.cards_for_run(retry.id)], [targets[1].variant_id])
        await self.executor(connector).execute(await self.stores.runs.claim_next_run())
        self.assertEqual((await self.stores.runs.get_run(retry.id)).status, 'completed')

    async def test_stop_serializes_after_result_transaction_and_finish_wins_if_first(self):
        await self.add()
        run = await self.stores.runs.start_direct_run()
        target, = await self.stores.runs.cards_for_run(run.id)
        entered, release = asyncio.Event(), asyncio.Event()
        original = self.stores.runs._begin_result
        async def hold(*args):
            result = await original(*args)
            entered.set()
            await release.wait()
            return result
        with patch.object(self.stores.runs, '_begin_result', hold):
            saving = asyncio.create_task(self.stores.runs.save_result(run.lease, target, await support.VariantConnector().get_product('123:10')))
            stopping = None
            try:
                await asyncio.wait_for(entered.wait(), 3)
                stopping = asyncio.create_task(self.stores.runs.stop_run(run.id))
                await asyncio.sleep(.02)
                self.assertFalse(stopping.done())
            finally:
                release.set()
                await saving
            self.assertEqual((await stopping).success_count, 1)
        await self.stores.runs.cancel_run(run.lease)
        run = await self.stores.runs.start_direct_run()
        target, = await self.stores.runs.cards_for_run(run.id)
        await self.stores.runs.save_result(run.lease, target, await support.VariantConnector().get_product('123:10'))
        await self.stores.runs.finish_run(run.lease)
        self.assertEqual((await self.stores.runs.stop_run(run.id)).status, 'completed')

    async def test_claim_stop_race_and_stale_stopping_recovery(self):
        await self.add()
        for _ in range(4):
            run = await self.stores.runs.create_queued_run()
            stopping, claimed = await asyncio.gather(self.stores.runs.stop_run(run.id), self.stores.runs.claim_next_run())
            if claimed:
                self.assertEqual(stopping.status, 'stopping')
                async with self.db.session() as s, s.begin():
                    await s.execute(text("UPDATE collection_runs SET heartbeat_at=now()-interval '2 minutes' WHERE id=:id"), {'id': run.id})
                self.assertEqual(await self.stores.runs.fail_stale_runs(), 1)
                failed = await self.stores.runs.get_run(run.id)
                self.assertEqual(failed.status, 'failed')
                self.assertEqual(failed.errors[0]['type'], 'WorkerStopped')
            else: self.assertEqual(stopping.status, 'cancelled')

    async def test_worker_stops_then_runs_next_collection(self):
        from price_watch.worker import CollectionWorker
        await self.add()
        queued = await self.stores.runs.create_queued_run(discover_all=True)
        entered, cleanup, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
        class Waiting(support.VariantConnector):
            @asynccontextmanager
            async def collection_session(self):
                try: yield
                finally:
                    cleanup.set()
                    await release.wait()
            async def get_product(self, ref):
                entered.set()
                await asyncio.Event().wait()
        async def factory(run):
            return ConnectorRegistry([Waiting() if run.id == queued.id else support.VariantConnector()])
        worker = CollectionWorker(self.stores.runs, factory, execution=self.stores.runs)
        worker._executor.heartbeat_interval = .01
        task = asyncio.create_task(worker.run_once())
        try:
            await asyncio.wait_for(entered.wait(), 3)
            self.assertEqual((await self.client.post(f'/api/runs/{queued.id}/stop')).json()['status'], 'stopping')
            await asyncio.wait_for(cleanup.wait(), 3)
            self.assertFalse(task.done())
            release.set()
            self.assertTrue(await asyncio.wait_for(task, 3))
            self.assertEqual((await self.stores.runs.get_run(queued.id)).status, 'cancelled')
            next_run = await self.stores.runs.create_queued_run()
            self.assertTrue(await worker.run_once())
            self.assertEqual((await self.stores.runs.get_run(next_run.id)).status, 'completed')
        finally:
            release.set()
            if not task.done(): task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@unittest.skipUnless(os.environ.get('TEST_DATABASE_URL'), 'requires disposable TEST_DATABASE_URL')
class StopMigrationTests(unittest.TestCase):
    def test_upgrade_preserves_all_rows_and_accepts_new_states(self):
        from uuid import uuid4
        from alembic import command
        from sqlalchemy.engine import make_url
        from price_watch.infrastructure.postgres import Database, MigrationRunner
        schema = 'stop_migration_' + uuid4().hex
        base = Database(os.environ['TEST_DATABASE_URL'])
        with base.engine.begin() as c: c.execute(text(f'CREATE SCHEMA {schema}'))
        db = Database(str(make_url(base.url).update_query_dict({'options': '-csearch_path=' + schema})))
        try:
            config = MigrationRunner(db)._config()
            with patch('logging.config.fileConfig'): command.upgrade(config, '0023_purchase_criteria')
            with db.engine.begin() as c:
                c.execute(text("INSERT INTO marketplace_cards(marketplace,external_id) VALUES ('ozon','123')"))
                c.execute(text("INSERT INTO card_variants(card_id,marketplace,external_id,tracking_enabled) VALUES (1,'ozon','123',true)"))
                c.execute(text('UPDATE marketplace_cards SET primary_variant_id=1'))
                c.execute(text("INSERT INTO collection_runs(status,total_count,success_count) VALUES ('completed',1,1),('queued',1,0)"))
                c.execute(text("INSERT INTO collection_run_targets(run_id,card_id,variant_id,position,status) VALUES (1,1,1,0,'succeeded'),(2,1,1,0,'pending')"))
                c.execute(text("INSERT INTO price_history(card_id,variant_id,collection_run_id,price,availability,observed_at,snapshot) VALUES (1,1,1,100,'in_stock',now(),'{\"keep\": true}')"))
                tables = ['marketplace_cards','card_variants','collection_runs','collection_run_targets','price_history','purchase_settings']
                before = {t: c.execute(text(f'SELECT * FROM {t} ORDER BY 1')).all() for t in tables}
            with patch('logging.config.fileConfig'): command.upgrade(config, 'head')
            with db.engine.begin() as c:
                for t in tables: self.assertEqual(c.execute(text(f'SELECT * FROM {t} ORDER BY 1')).all(), before[t])
                c.execute(text("UPDATE collection_runs SET status='stopping' WHERE id=2"))
                c.execute(text("UPDATE collection_runs SET status='cancelled' WHERE id=2"))
        finally:
            db.close()
            with base.engine.begin() as c: c.execute(text(f'DROP SCHEMA {schema} CASCADE'))
            base.close()
