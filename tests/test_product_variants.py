"""Product ownership, exact SKU collection and data-preserving migration."""
from tests.variant_tracking_support import manual_queue
import copy
import os
import unittest
from contextlib import asynccontextmanager
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from alembic import command
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from marketplace_connector import ConnectorRegistry
from marketplace_connector.domain.models import Availability, MarketplaceCard, ProductRef, ProductVariant
from price_watch.api import create_app
from price_watch.application.run_executor import RunExecutor
from price_watch.bootstrap import create_postgres_stores
from price_watch.domain.models import LeaseLost
from price_watch.infrastructure.postgres import AsyncDatabase, Database, MigrationRunner


class VariantConnector:
    marketplace = 'wildberries'

    def __init__(self, fail=()):
        self.fail = set(fail)
        self.calls = []
        self.sizes = ['10', '20']
        self.opens = 0

    @asynccontextmanager
    async def collection_session(self):
        self.opens += 1
        yield

    async def get_product(self, ref):
        self.calls.append(ref)
        article, size = ref.split(':')
        if size in self.fail:
            raise RuntimeError('Synthetic SKU failure')
        return MarketplaceCard(ProductRef(self.marketplace, ref), 'Товар', self.url(article, size), Availability.IN_STOCK,
            Decimal(size), variants=tuple(ProductVariant(ProductRef(self.marketplace, f'{article}:{s}'), f'Размер {s}',
            self.url(article,s), Availability.IN_STOCK, options={'Размер':s}) for s in self.sizes))

    @staticmethod
    def url(article, size):
        return f'https://www.wildberries.ru/catalog/{article}/detail.aspx?size={size}'


@unittest.skipUnless(os.environ.get('TEST_DATABASE_URL'), 'requires disposable TEST_DATABASE_URL')
class ProductVariantTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        if not getattr(self, "automatic_initial_refresh", False):
            manual_queue(self)
        self.schema = 'product_variants_' + uuid4().hex
        self.base = Database(os.environ['TEST_DATABASE_URL'])
        with self.base.engine.begin() as c:
            c.execute(text(f'CREATE SCHEMA {self.schema}'))
        self.sync = Database(str(make_url(self.base.url).update_query_dict({'options':'-csearch_path='+self.schema})))
        with patch('logging.config.fileConfig'):
            MigrationRunner(self.sync).apply()
        self.db = await AsyncDatabase(self.sync.url).open()
        self.stores = create_postgres_stores(self.db)
        self.client = AsyncClient(transport=ASGITransport(app=create_app(services=self.stores.api)), base_url='http://test')

    async def asyncTearDown(self):
        await self.client.aclose()
        await self.db.close()
        self.sync.close()
        with self.base.engine.begin() as c:
            c.execute(text(f'DROP SCHEMA {self.schema} CASCADE'))
        self.base.close()

    def executor(self, connector):
        async def factory(run):
            return ConnectorRegistry([connector])
        from tests.variant_tracking_support import InitialDiscoveryExecutor
        executor_type = RunExecutor if getattr(self, "automatic_initial_refresh", False) else InitialDiscoveryExecutor
        return executor_type(self.stores.runs, factory)

    async def add(self, ref='123:10'):
        response = await self.client.post('/api/cards', json={'marketplace':'wildberries','externalId':ref,'tags':['тест']})
        self.assertEqual(response.status_code,201,response.text)
        self.assertEqual(response.json()['externalId'],ref.split(':')[0])
        return response.json()

    async def test_discovery_collects_each_sku_and_primary_switch_preserves_history(self):
        card = await self.add()
        connector = VariantConnector()
        result = await self.executor(connector).collect(card['id'])
        self.assertEqual((result.total_count,result.success_count,result.failure_count),(2,2,0))
        self.assertEqual(connector.calls,['123:10','123:20'])
        self.assertEqual(connector.opens,1)
        variants = (await self.client.get(f'/api/cards/{card["id"]}/variants')).json()
        self.assertEqual([v['currentPrice'] for v in variants],['10.00','20.00'])
        before = (await self.client.get(f'/api/cards/{card["id"]}/chart')).json()
        self.assertEqual({p['variantId'] for p in before['points']},{v['id'] for v in variants})
        switched = await self.client.patch(f'/api/cards/{card["id"]}',json={'primaryVariantId':variants[1]['id']})
        self.assertEqual(switched.status_code,200,switched.text)
        self.assertEqual(switched.json()['currentPrice'],'20.00')
        catalog = (await self.client.get('/api/catalog')).json()
        self.assertEqual(len(catalog['cards']),1)
        self.assertEqual(catalog['cards'][0]['currentPrice'],'20.00')
        self.assertEqual((await self.client.get(f'/api/cards/{card["id"]}/chart')).json(),before)
        await self.executor(connector).collect(card['id'])
        self.assertEqual((await self.client.get(f'/api/cards/{card["id"]}/chart')).json(),before)
        filtered = (await self.client.get(f'/api/cards/{card["id"]}/history?variantId={variants[0]["id"]}')).json()
        self.assertEqual([h['price'] for h in filtered['history']],['10.00'])
        self.assertEqual(filtered['statistics']['minimumPrice'],'10.00')

    async def test_partial_error_retry_only_failed_and_stale_lease_rejected(self):
        card = await self.add()
        connector = VariantConnector(fail=['20'])
        result = await self.executor(connector).collect(card['id'])
        self.assertEqual((result.success_count,result.failure_count),(1,1))
        retry = await self.stores.runs.create_retry_run(result.run_id)
        targets = await self.stores.runs.cards_for_run(retry.id)
        self.assertEqual([c.ref.external_id for c in targets],['123:20'])
        owned = await self.stores.runs.claim_next_run()
        connector.fail.clear()
        connector.calls.clear()
        await self.executor(connector).execute(owned)
        self.assertEqual(connector.calls,['123:20'])
        snapshot = await connector.get_product('123:20')
        with self.assertRaises(LeaseLost):
            await self.stores.runs.save_result(owned.lease,targets[0],snapshot)
        self.assertEqual(len((await self.client.get(f'/api/cards/{card["id"]}/chart')).json()['points']),2)

    async def test_invalid_identity_and_foreign_primary_rejected_atomically(self):
        first, other = await self.add(), await self.add('456:10')
        path=f'/api/cards/{first["id"]}'
        for payload in ({'marketplace':'aliexpress'},{'externalId':'456'},{'primaryVariantId':other['primaryVariantId'],'title':'Must not change'},
                        {'url':VariantConnector.url('456','10')}):
            self.assertEqual((await self.client.patch(path,json=payload)).status_code,422)
        self.assertIsNone((await self.client.get(path)).json()['title'])
        self.assertEqual((await self.client.get(f'{path}/history?variantId={other["primaryVariantId"]}')).status_code,422)
        cleared=await self.client.patch(path,json={'title':None,'url':None,'tags':[]})
        self.assertEqual(cleared.status_code,200,cleared.text)
        self.assertEqual((cleared.json()['title'],cleared.json()['url'],cleared.json()['tags']),(None,None,[]))

    async def test_adding_known_variant_reuses_product_and_duplicate_is_conflict(self):
        first=await self.add()
        second=await self.add('123:20')
        self.assertEqual(first['id'],second['id'])
        self.assertEqual((await self.client.post('/api/cards',json={'marketplace':'wildberries','externalId':'123:20'})).status_code,409)
        self.assertEqual(len((await self.client.get('/api/catalog')).json()['cards']),1)

    async def test_sku_quantity_and_display_mode_are_independent_of_history_and_primary(self):
        card = await self.add()
        await self.executor(VariantConnector()).collect(card['id'])
        path = f'/api/cards/{card["id"]}'
        variants = (await self.client.get(path + '/variants')).json()
        self.assertEqual([variant['quantity'] for variant in variants], [1, 1])
        self.assertFalse(card['showLowestUnitPrice'])
        chart_before = (await self.client.get(path + '/chart')).json()
        primary_path = f'{path}/variants/{variants[0]["id"]}'
        for value in (0, -1, 1.5, 2.0, '2', True, None, 2_147_483_648):
            with self.subTest(quantity=value):
                invalid = await self.client.patch(primary_path, json={'quantity': value})
                self.assertEqual(invalid.status_code, 422, invalid.text)
                self.assertEqual(invalid.json()['error']['field'], 'quantity')
        valid = await self.client.patch(primary_path, json={'quantity': 3})
        self.assertEqual(valid.status_code, 200, valid.text)
        self.assertEqual(valid.json(), {**variants[0], 'quantity': 3})
        view = (await self.client.patch(path, json={'showLowestUnitPrice': True})).json()
        self.assertEqual(view['primaryVariantId'], variants[0]['id'])
        self.assertEqual(view['primaryVariantQuantity'], 3)
        self.assertTrue(view['showLowestUnitPrice'])
        self.assertEqual(view['currentPrice'], '10.00')
        catalog = (await self.client.get('/api/catalog')).json()['cards'][0]
        self.assertEqual(catalog['primaryVariantQuantity'], 3)
        self.assertEqual(catalog['currentPrice'], '10.00')
        self.assertEqual((await self.client.get(path + '/chart')).json(), chart_before)
        second = await self.add('456:10')
        second_path = f'/api/cards/{second["id"]}'
        foreign = await self.client.patch(f'{second_path}/variants/{variants[0]["id"]}', json={'quantity': 5})
        self.assertEqual(foreign.status_code, 404, foreign.text)
        self.assertEqual((await self.client.get(path + '/variants')).json(), [valid.json(), variants[1]])
        other_id = variants[1]['id']
        quantity = await self.client.patch(f'{path}/variants/{other_id}', json={'quantity': 7})
        self.assertEqual(quantity.status_code, 200, quantity.text)
        catalog = (await self.client.get('/api/catalog')).json()
        self.assertIsNone(catalog['cards'][0]['displayVariant'])
        tracking = await self.client.patch(path + '/variant-tracking', json={'enabled': True, 'variantId': other_id})
        self.assertEqual(tracking.status_code, 200, tracking.text)
        grouped = await self.client.post('/api/groups', json={'name': 'Наборы', 'cardIds': [card['id']]})
        self.assertEqual(grouped.status_code, 201, grouped.text)
        catalog = (await self.client.get('/api/catalog')).json()
        visible = catalog['cards'][0]
        self.assertEqual(visible['displayVariant'], {
            'variantId': other_id,
            'currentPrice': '20.00',
            'quantity': 7,
            'currentAvailability': 'in_stock',
            'lastCollectedAt': variants[1]['updatedAt'],
        })
        self.assertEqual(catalog['groups'][0]['currentPrice'], '20.00')
        self.assertEqual(visible['currentPrice'], '10.00')
        self.assertEqual(visible['purchaseAssessment']['currentPrice'], '10.00')
        self.assertEqual((await self.client.get(path + '/chart')).json(), chart_before)
        disabled = (await self.client.patch(path, json={'showLowestUnitPrice': False})).json()
        self.assertFalse(disabled['showLowestUnitPrice'])
        self.assertEqual(disabled['primaryVariantQuantity'], 3)
        catalog = (await self.client.get('/api/catalog')).json()
        self.assertIsNone(catalog['cards'][0]['displayVariant'])
        self.assertEqual(catalog['groups'][0]['currentPrice'], '10.00')

    async def test_transfer_v3_roundtrip_and_independent_merge(self):
        card=await self.add()
        await self.executor(VariantConnector()).collect(card['id'])
        variants=(await self.client.get(f'/api/cards/{card["id"]}/variants')).json()
        await self.client.patch(f'/api/cards/{card["id"]}',json={'primaryVariantId':variants[1]['id']})
        path = f'/api/cards/{card["id"]}'
        self.assertEqual((await self.client.patch(path, json={'showLowestUnitPrice': True})).status_code, 200)
        self.assertEqual((await self.client.patch(f'{path}/variants/{variants[1]["id"]}', json={'quantity': 12})).status_code, 200)
        exported=(await self.client.get('/api/cards/export')).json()
        self.assertEqual(exported['version'],3)
        self.assertEqual(exported['cards'][0]['primaryExternalId'],'123:20')
        self.assertTrue(exported['cards'][0]['showLowestUnitPrice'])
        self.assertEqual(exported['cards'][0]['variants'][1]['quantity'], 12)
        self.assertEqual((await self.client.delete(f'/api/cards/{card["id"]}')).status_code,204)
        imported=await self.client.post('/api/cards/import',json=exported)
        self.assertEqual(imported.status_code,200,imported.text)
        self.assertEqual((await self.client.get('/api/cards/export')).json(),exported)
        duplicate=await self.client.post('/api/cards/import',json=exported)
        self.assertEqual(duplicate.json()['observationsAdded'],0)
        old_v3 = copy.deepcopy(exported)
        del old_v3['cards'][0]['showLowestUnitPrice']
        for variant in old_v3['cards'][0]['variants']:
            del variant['quantity']
        self.assertEqual((await self.client.post('/api/cards/import', json=old_v3)).status_code, 200)
        self.assertEqual((await self.client.get('/api/cards/export')).json(), exported)
        imported_id = (await self.client.get('/api/catalog')).json()['cards'][0]['id']
        self.assertEqual((await self.client.delete(f'/api/cards/{imported_id}')).status_code, 204)
        self.assertEqual((await self.client.post('/api/cards/import', json=old_v3)).status_code, 200)
        restored = (await self.client.get('/api/cards/export')).json()['cards'][0]
        self.assertFalse(restored['showLowestUnitPrice'])
        self.assertEqual([variant['quantity'] for variant in restored['variants']], [1, 1])
        bad=copy.deepcopy(exported);bad['cards'][0]['variants'][0]['externalId']='999:10'
        self.assertEqual((await self.client.post('/api/cards/import',json=bad)).status_code,422)
        old=copy.deepcopy(exported);old['version']=2
        self.assertEqual((await self.client.post('/api/cards/import',json=old)).status_code,422)

    async def test_primary_projects_all_variant_fields_without_recollection(self):
        from dataclasses import replace
        class DetailsConnector(VariantConnector):
            async def get_product(inner, ref):
                card = await super().get_product(ref)
                return replace(card, title='Название '+ref, image_url='https://img.test/'+ref+'.webp',
                    variants=tuple(replace(v, image_url='https://img.test/'+v.ref.external_id+'.webp') for v in card.variants))
        card = await self.add()
        connector = DetailsConnector()
        await self.executor(connector).collect(card['id'])
        path = f'/api/cards/{card["id"]}'
        variants = (await self.client.get(path+'/variants')).json()
        self.assertEqual([v['productTitle'] for v in variants], ['Название 123:10', 'Название 123:20'])
        # Discovery names must not overwrite the selected variant's own name.
        self.assertEqual((await self.client.get(path)).json()['title'], 'Название 123:10')
        switched = (await self.client.patch(path,json={'primaryVariantId':variants[1]['id']})).json()
        self.assertEqual(switched['title'], 'Название 123:20')
        self.assertEqual(switched['imageUrl'], 'https://img.test/123:20.webp')
        self.assertEqual(switched['url'], connector.url('123','20'))
        self.assertEqual(switched['options'], {'Размер':'20'})
        self.assertEqual(switched['currentPrice'], '20.00')
        calls = connector.calls.copy()
        await self.client.patch(path,json={'title':'Мой вариант', 'url':None})
        await self.client.patch(path,json={'primaryVariantId':variants[0]['id']})
        first = (await self.client.get(path)).json()
        self.assertEqual(first['title'], 'Название 123:10')
        self.assertEqual(first['imageUrl'], 'https://img.test/123:10.webp')
        self.assertEqual(connector.calls, calls)

    async def test_discovery_keeps_initial_user_title_on_new_primary(self):
        from dataclasses import replace
        class DiscoveryConnector(VariantConnector):
            async def get_product(inner, ref):
                if ':' not in ref:
                    card = await super().get_product(ref+':10')
                    return replace(card, ref=ProductRef('wildberries', ref), price=None)
                return await super().get_product(ref)
        response = await self.client.post('/api/cards', json={'marketplace':'wildberries','externalId':'123','title':'Мой товар'})
        card = response.json()
        result = await self.executor(DiscoveryConnector()).collect(card['id'])
        self.assertEqual(result.failure_count,0)
        view = (await self.client.get(f'/api/cards/{card["id"]}')).json()
        self.assertEqual(view['title'],'Мой товар')
        variants = (await self.client.get(f'/api/cards/{card["id"]}/variants')).json()
        self.assertEqual(next(v['productTitle'] for v in variants if v['externalId']=='123:20'),'Товар')

    async def test_photo_only_refresh_and_missing_photo_preserve_history(self):
        from dataclasses import replace
        class ImageConnector(VariantConnector):
            image = 'https://img.test/one.webp'
            async def get_product(inner, ref):
                card = await super().get_product(ref)
                return replace(card, image_url=inner.image,
                    variants=tuple(replace(v,image_url=inner.image) for v in card.variants))
        card = await self.add()
        path = f'/api/cards/{card["id"]}'
        connector = ImageConnector()
        await self.executor(connector).collect(card['id'])
        before = (await self.client.get(path+'/chart')).json()
        connector.image = 'https://img.test/two.webp'
        await self.executor(connector).collect(card['id'])
        self.assertEqual((await self.client.get(path)).json()['imageUrl'], connector.image)
        connector.image = None
        await self.executor(connector).collect(card['id'])
        self.assertEqual((await self.client.get(path)).json()['imageUrl'], 'https://img.test/two.webp')
        self.assertEqual((await self.client.get(path+'/chart')).json(), before)
        exported = (await self.client.get('/api/cards/export')).json()
        self.assertTrue(all(v['imageUrl']=='https://img.test/two.webp' for v in exported['cards'][0]['variants']))
        await self.client.delete(path)
        self.assertEqual((await self.client.post('/api/cards/import',json=exported)).status_code,200)
        self.assertEqual((await self.client.get('/api/cards/export')).json(),exported)



@unittest.skipUnless(os.environ.get('TEST_DATABASE_URL'), 'requires disposable TEST_DATABASE_URL')
class ProductVariantMigrationTests(unittest.TestCase):
    def setUp(self):
        self.schema='variant_migration_'+uuid4().hex
        self.base=Database(os.environ['TEST_DATABASE_URL'])
        with self.base.engine.begin() as c:c.execute(text(f'CREATE SCHEMA {self.schema}'))
        self.db=Database(str(make_url(self.base.url).update_query_dict({'options':'-csearch_path='+self.schema})))
        self.config=MigrationRunner(self.db)._config()
        with patch('logging.config.fileConfig'):command.upgrade(self.config,'0017_bounded_diagnostics')

    def tearDown(self):
        self.db.close()
        with self.base.engine.begin() as c:c.execute(text(f'DROP SCHEMA {self.schema} CASCADE'))
        self.base.close()

    def seed(self, conflict=False):
        with self.db.engine.begin() as c:
            c.execute(text("INSERT INTO marketplace_cards(id,marketplace,external_id,title,url) OVERRIDING SYSTEM VALUE VALUES (11,'wildberries','123:10','Товар','https://www.wildberries.ru/catalog/123/detail.aspx?size=10'),(22,'wildberries','123:20',:title,'https://www.wildberries.ru/catalog/123/detail.aspx?size=20'),(33,'aliexpress','999','Неполный',NULL)"),{'title':'Разное' if conflict else 'Товар'})
            c.execute(text("INSERT INTO price_history(card_id,price,availability,observed_at,snapshot) VALUES (11,10,'in_stock',now(),'{\"keep\": 1}'),(22,20,'in_stock',now(),'{\"keep\": 2}'),(33,30,'in_stock',now(),'{\"keep\": 3}')"))
            c.execute(text("INSERT INTO collection_runs(id,status,total_count,success_count) OVERRIDING SYSTEM VALUE VALUES (1,'completed',2,2)"))
            c.execute(text("INSERT INTO collection_run_targets(run_id,card_id,position,status) VALUES (1,11,0,'succeeded'),(1,22,1,'succeeded')"))

    def test_migration_keeps_ids_history_snapshot_and_distinct_targets(self):
        self.seed()
        with patch('logging.config.fileConfig'):command.upgrade(self.config,'head')
        with self.db.engine.connect() as c:
            self.assertEqual(c.execute(text('SELECT id,external_id FROM marketplace_cards ORDER BY id')).all(),[(11,'123'),(33,'999')])
            self.assertEqual(c.execute(text('SELECT id,card_id,external_id FROM card_variants ORDER BY id')).all(),[(11,11,'123:10'),(22,11,'123:20'),(33,33,'999')])
            self.assertEqual(c.execute(text('SELECT DISTINCT quantity FROM card_variants')).scalars().all(), [1])
            self.assertEqual(c.execute(text('SELECT DISTINCT show_lowest_unit_price FROM marketplace_cards')).scalars().all(), [False])
            rows=c.execute(text('SELECT card_id,variant_id,price,snapshot FROM price_history ORDER BY variant_id')).all()
            self.assertEqual([(r.card_id,r.variant_id,r.price,r.snapshot) for r in rows],[(11,11,10,{'keep':1}),(11,22,20,{'keep':2}),(33,33,30,{'keep':3})])
            self.assertEqual(c.execute(text('SELECT card_id,variant_id FROM collection_run_targets ORDER BY position')).all(),[(11,11),(11,22)])

    def test_conflict_fails_before_schema_or_data_change(self):
        self.seed(conflict=True)
        with patch('logging.config.fileConfig'),self.assertRaisesRegex(RuntimeError,'Конфликт'):
            command.upgrade(self.config,'head')
        with self.db.engine.connect() as c:
            self.assertEqual(c.scalar(text('SELECT count(*) FROM marketplace_cards')),3)
            self.assertEqual(c.scalar(text('SELECT count(*) FROM price_history')),3)
            self.assertIsNone(c.scalar(text("SELECT to_regclass('card_variants')")))

    def test_variant_details_migration_preserves_primary_and_recovers_exact_snapshot(self):
        self.seed()
        with patch('logging.config.fileConfig'): command.upgrade(self.config,'0018_product_variants')
        with self.db.engine.begin() as c:
            c.execute(text("UPDATE marketplace_cards SET title='Моё название',image_url='https://img.test/main.webp' WHERE id=11"))
            c.execute(text("UPDATE price_history SET snapshot=CAST(:snapshot AS jsonb) WHERE variant_id=22"),
                {'snapshot':'{"ref":{"marketplace":"wildberries","external_id":"123:20"},"title":"Второй","image_url":"https://img.test/second.webp"}'})
            c.execute(text("""INSERT INTO price_history(card_id,variant_id,price,availability,observed_at,snapshot)
                SELECT card_id,variant_id,21,availability,observed_at+interval '1 minute',
                    jsonb_set(snapshot,'{image_url}','null'::jsonb) FROM price_history WHERE variant_id=22"""))
            before=c.execute(text('SELECT id,price,snapshot FROM price_history ORDER BY id')).all()
        with patch('logging.config.fileConfig'): command.upgrade(self.config,'head')
        with self.db.engine.connect() as c:
            self.assertEqual(c.execute(text('SELECT id,product_title,image_url FROM card_variants ORDER BY id')).all(),
                [(11,'Моё название','https://img.test/main.webp'),(22,'Второй','https://img.test/second.webp'),(33,'Неполный',None)])
            self.assertEqual(c.execute(text('SELECT id,price,snapshot FROM price_history ORDER BY id')).all(),before)
            columns={r[0] for r in c.execute(text("SELECT column_name FROM information_schema.columns WHERE table_schema=:schema AND table_name='marketplace_cards'"),{'schema':self.schema})}
            self.assertTrue({'title','url','image_url'}.isdisjoint(columns))

    def test_active_run_blocks_variant_details_migration_before_changes(self):
        self.seed()
        with patch('logging.config.fileConfig'): command.upgrade(self.config,'0018_product_variants')
        with self.db.engine.begin() as c:
            c.execute(text("UPDATE collection_runs SET status='running' WHERE id=1"))
        with patch('logging.config.fileConfig'),self.assertRaisesRegex(RuntimeError,'Завершите активный сбор'):
            command.upgrade(self.config,'head')
        with self.db.engine.connect() as c:
            columns={r[0] for r in c.execute(text("SELECT column_name FROM information_schema.columns WHERE table_schema=:schema AND table_name='card_variants'"),{'schema':self.schema})}
            self.assertNotIn('image_url',columns)
