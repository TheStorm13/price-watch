"""Manual full refresh goes through API, durable queue and normal executor."""
import os
import unittest
from sqlalchemy import text
from marketplace_connector import ConnectorRegistry
from price_watch.worker import CollectionWorker
from tests import test_product_variants as support


@unittest.skipUnless(os.environ.get('TEST_DATABASE_URL'), 'requires disposable TEST_DATABASE_URL')
class FullPriceRefreshTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = support.ProductVariantTests.asyncSetUp
    asyncTearDown = support.ProductVariantTests.asyncTearDown

    async def add(self, ref):
        response = await self.client.post('/api/cards', json={'marketplace': 'wildberries', 'externalId': ref})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    async def enqueue(self, payload):
        response = await self.client.post('/api/runs', json=payload)
        self.assertEqual(response.status_code, 202, response.text)
        return response.json()['id']

    async def test_full_refresh_known_and_discovered_targets_preserves_preferences_and_retry(self):
        first = await self.add('123:10')
        second = await self.add('456:10')
        connector = support.VariantConnector()
        async def factory(run):
            return ConnectorRegistry([connector])
        worker = CollectionWorker(self.stores.runs, factory, execution=self.stores.runs)
        # Ordinary global collection discovers neighbours but does not collect them.
        ordinary = await self.enqueue({})
        self.assertTrue(await worker.run_once())
        self.assertEqual(connector.calls, ['123:10', '456:10'])
        async with self.db.session() as s:
            before = (await s.execute(text('SELECT id, primary_variant_id FROM marketplace_cards ORDER BY id'))).all()
            history = (await s.execute(text('SELECT id, variant_id, price FROM price_history ORDER BY id'))).all()
        connector.calls.clear()
        connector.sizes.append('30')
        connector.fail = {'20'}
        full = await self.enqueue({'discoverAll': True})
        async with self.db.session() as s:
            row = (await s.execute(text('SELECT discover_all, is_full_collection FROM collection_runs WHERE id=:id'), {'id': full})).one()
            self.assertEqual(tuple(row), (True, True))
        self.assertEqual(len(await self.stores.runs.cards_for_run(full)), 4)
        self.assertTrue(await worker.run_once())
        expected = {f'{article}:{size}' for article in ['123', '456'] for size in ['10', '20', '30']}
        self.assertEqual(set(connector.calls), expected)
        self.assertEqual(len([ref for ref in connector.calls if not ref.endswith(':20')]), 4)
        # ProductService retries transient failures; durable targets remain unique.
        result = await self.stores.runs.get_run(full)
        self.assertEqual((result.total_count, result.success_count, result.failure_count), (6, 4, 2))
        async with self.db.session() as s:
            self.assertEqual((await s.execute(text('SELECT id, primary_variant_id FROM marketplace_cards ORDER BY id'))).all(), before)
            self.assertFalse(await s.scalar(text('SELECT bool_or(tracking_enabled) FROM card_variants')))
            retained = (await s.execute(text('SELECT id, variant_id, price FROM price_history WHERE id = ANY(:ids) ORDER BY id'), {'ids': [r.id for r in history]})).all()
            self.assertEqual(retained, history)
            self.assertEqual(await s.scalar(text('SELECT count(*) FROM collection_run_targets WHERE run_id=:id'), {'id': full}), 6)
        # Retry only failed untracked SKUs, without discovering another new size.
        connector.calls.clear()
        connector.fail.clear()
        connector.sizes.append('40')
        response = await self.client.post(f'/api/runs/{full}/retry')
        self.assertEqual(response.status_code, 202, response.text)
        self.assertTrue(await worker.run_once())
        self.assertEqual(connector.calls, ['123:20', '456:20'])
        retry = await self.stores.runs.get_run(response.json()['id'])
        self.assertEqual((retry.total_count, retry.success_count), (2, 2))
        ordinary_run = await self.stores.runs.get_run(ordinary)
        self.assertEqual(ordinary_run.total_count, 2)
        # Optional per-card scope includes untracked variants without another card.
        single = await self.enqueue({'cardId': first['id'], 'discoverAll': True})
        self.assertEqual({c.ref.external_id for c in await self.stores.runs.cards_for_run(single)}, {'123:10', '123:20', '123:30', '123:40'})
        self.assertNotEqual(first['id'], second['id'])

    async def test_full_refresh_errors_do_not_create_empty_runs(self):
        empty = await self.client.post('/api/runs', json={'discoverAll': True})
        self.assertEqual(empty.status_code, 409)
        missing = await self.client.post('/api/runs', json={'cardId': 99999, 'discoverAll': True})
        self.assertEqual(missing.status_code, 404)
        async with self.db.session() as s:
            self.assertEqual(await s.scalar(text('SELECT count(*) FROM collection_runs')), 0)
