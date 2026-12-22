"""Reduced observed switchers with synthetic photos and exact SKU prices."""
import io
import json
import os
import unittest
from contextlib import asynccontextmanager, redirect_stdout
from copy import deepcopy
from pathlib import Path
from unittest.mock import AsyncMock, patch

from marketplace_connector.application.product_service import ConnectorRegistry
from marketplace_connector.connectors.ozon import AsyncOzonClient, OzonConnector, cli
from marketplace_connector.domain.models import Availability
from price_watch import cli as price_cli
from price_watch.worker import CollectionWorker
from tests import test_product_variants as support

COAT = '6535922816'
SHOES = '2936650207'
COAT_FAMILY = {COAT, '2795983513', '2536285301'}
FIXTURES = json.loads((Path(__file__).parent / 'fixtures/ozon/universal-aspects.json').read_text())
WIDGET = 'universalAspects-14703449-default-1'


def product(sku, **widgets):
    return json.dumps({'pageInfo': {'analyticsInfo': {'sku': sku}}, 'widgetStates': {
        'webProductHeading-1': {'title': f'Товар {sku}'},
        'webPrice-1': {'cardPrice': 100 + int(sku[-2:]), 'isAvailable': sku != '2536285301'},
        **widgets,
    }})


@asynccontextmanager
async def fixture_client(widgets):
    client = AsyncOzonClient('/tmp/unused-profile')
    transport = AsyncMock()
    transport.fetch.side_effect = lambda sku: product(sku, **widgets.get(sku, {}))

    @asynccontextmanager
    async def session():
        yield transport

    with patch.object(client, '_request_session', session), patch.object(client, 'collection_session', session):
        yield client, transport.fetch


class OzonUniversalAspectsTests(unittest.IsolatedAsyncioTestCase):
    async def test_links_and_selected_metadata_from_both_storefronts(self):
        widgets = {COAT: {WIDGET: json.dumps(FIXTURES[COAT])}, SHOES: {WIDGET: FIXTURES[SHOES]}}
        async with fixture_client(widgets) as (client, fetch):
            connector = OzonConnector(client)
            coat = await connector.get_product(COAT)
            shoes = await connector.get_product(SHOES)
            self.assertEqual(fetch.await_count, 2)

        self.assertEqual(coat.extensions, {})
        variants = {v.ref.external_id: v for v in coat.variants}
        self.assertEqual(set(variants), COAT_FAMILY)
        self.assertEqual(variants[COAT].options, {'Цвет': 'Черный муар', 'Размер': '52–54 RU / 52-54/182-188'})
        self.assertEqual(variants['2795983513'].options, {})
        self.assertEqual(coat.image_url, f'https://img.test/{COAT}.jpg')
        self.assertEqual(coat.price, 116)
        self.assertEqual(shoes.extensions, {})
        sizes = {v.ref.external_id: v.options['Размер'] for v in shoes.variants if 'Размер' in v.options}
        self.assertEqual(len(shoes.variants), 5)
        self.assertEqual(sizes, {
            '2936649523': '40 RU / 40', '2936649566': '41 RU / 41',
            SHOES: '42 RU / 42', '2936649286': '45 RU / 45',
        })
        self.assertEqual([v.ref.external_id for v in shoes.variants if v.selected], [SHOES])

    async def test_invalid_entries_and_continuation_keep_exact_product_and_valid_variants(self):
        widget = deepcopy(FIXTURES[COAT])
        variants = widget['items'][0]['imageAspect']['variants']
        variants[0]['common']['refreshDeeplink'] = 'https://evil.test/product/2795983513/'
        variants[1]['common']['refreshDeeplink'] = '/product/2536285301/?from_sku=123'
        variants.append({'common': {'refreshDeeplink': '/product/777/', 'isSelected': True}})
        variants[-2]['common']['isOutOfStock'] = True
        widget['items'][-1]['sizeAspect']['moreText']['action'] = {'link': '/more'}
        async with fixture_client({COAT: {WIDGET: widget}}) as (client, fetch):
            card = await OzonConnector(client).get_product(COAT)
            fetch.assert_awaited_once_with(COAT)
        self.assertEqual(card.price, 116)
        self.assertEqual(card.availability, Availability.IN_STOCK)
        self.assertEqual([v.ref.external_id for v in card.variants], [COAT])
        self.assertEqual(card.variants[0].availability, Availability.OUT_OF_STOCK)
        error = card.extensions['variant_discovery_error']
        for message in ('Ссылка Ozon', 'другому товару', 'Выбранный вариант', 'продолжение'):
            self.assertIn(message, error)

    async def test_size_base_sku_must_match_destination_and_source_must_match_current(self):
        widget = deepcopy(FIXTURES[SHOES])
        sizes = widget['items'][-1]['sizeAspect']['variants']
        wrong_base, wrong_source = (entry['common'] for entry in sizes[:2])
        wrong_base['refreshDeeplink'] = wrong_base['refreshDeeplink'].replace(
            'size_aspect_base_sku=2936649523', 'size_aspect_base_sku=2936650207')
        wrong_source['refreshDeeplink'] = wrong_source['refreshDeeplink'].replace(
            'originSku=2936650207', 'originSku=2936649566')
        async with fixture_client({SHOES: {WIDGET: widget}}) as (client, _):
            card = await OzonConnector(client).get_product(SHOES)
        self.assertEqual({v.ref.external_id for v in card.variants}, {SHOES, '2936646722', '2936649286'})
        self.assertEqual(card.price, 107)
        error = card.extensions['variant_discovery_error']
        self.assertIn('Ссылка размера не совпадает', error)
        self.assertIn('Ссылка варианта относится к другому товару', error)

    async def test_limit_counts_unique_skus_and_preserves_selected_metadata(self):
        async with fixture_client({COAT: {WIDGET: FIXTURES[COAT]}}) as (client, _):
            with patch('marketplace_connector.connectors.ozon.universal_aspects.MAX_VARIANTS', 2):
                card = await OzonConnector(client).get_product(COAT)
        self.assertEqual({v.ref.external_id for v in card.variants}, {COAT, '2795983513'})
        self.assertEqual(next(v for v in card.variants if v.selected).options['Размер'],
                         '52–54 RU / 52-54/182-188')
        self.assertIn('предел 2 SKU', card.extensions['variant_discovery_error'])

    async def test_missing_malformed_and_legacy_widgets(self):
        cases = [
            ({}, False),
            ({WIDGET: '['}, True),
            ({WIDGET: {}}, True),
            ({WIDGET: '[', 'webAspects-1': {'aspects': []}}, False),
        ]
        for widgets, has_error in cases:
            with self.subTest(widgets=widgets):
                async with fixture_client({COAT: widgets}) as (client, _):
                    card = await OzonConnector(client).get_product(COAT)
                self.assertEqual(card.price, 116)
                self.assertEqual(card.variants, ())
                self.assertEqual('variant_discovery_error' in card.extensions, has_error)

    async def test_numeric_cli_normalized_and_raw_without_database(self):
        widgets = {COAT: {WIDGET: FIXTURES[COAT]}}
        for raw in (False, True):
            with self.subTest(raw=raw):
                async with fixture_client(widgets) as (client, fetch):
                    args = cli.build_parser().parse_args([COAT] + (['--raw'] if raw else []))
                    output = io.StringIO()
                    with patch.dict(os.environ, {}, clear=True), patch.object(
                        cli, 'AsyncOzonClient', return_value=client
                    ), redirect_stdout(output):
                        self.assertEqual(await cli._run(args), 0)
                    fetch.assert_awaited_once_with(COAT)
                if raw:
                    self.assertEqual(output.getvalue(), product(COAT, **widgets[COAT]) + '\n')
                else:
                    result = json.loads(output.getvalue())
                    self.assertEqual({variant['ref']['external_id'] for variant in result['variants']}, COAT_FAMILY)


@unittest.skipUnless(os.environ.get('TEST_DATABASE_URL'), 'requires disposable TEST_DATABASE_URL')
class OzonUniversalAspectsCollectionTests(unittest.IsolatedAsyncioTestCase):
    automatic_initial_refresh = True
    asyncSetUp = support.ProductVariantTests.asyncSetUp
    asyncTearDown = support.ProductVariantTests.asyncTearDown

    async def test_initial_worker_and_recurring_direct_cli(self):
        response = await self.client.post('/api/cards', json={'marketplace': 'ozon', 'externalId': COAT})
        self.assertEqual(response.status_code, 201, response.text)
        card_id = response.json()['id']

        async with fixture_client({COAT: {WIDGET: FIXTURES[COAT]}}) as (client, fetch):
            registry = ConnectorRegistry([OzonConnector(client)])

            async def factory(run):
                return registry

            worker = CollectionWorker(self.stores.runs, factory, execution=self.stores.runs)
            self.assertTrue(await worker.run_once())
            self.assertEqual({call.args[0] for call in fetch.await_args_list}, COAT_FAMILY)
            self.assertEqual(fetch.await_count, 3)
            path = f'/api/cards/{card_id}/variants'
            variants = {v['externalId']: v for v in (await self.client.get(path)).json()}
            self.assertEqual(set(variants), COAT_FAMILY)
            self.assertTrue(all(not v['trackingEnabled'] for v in variants.values()))
            self.assertEqual(variants['2795983513']['currentPrice'], '113.00')
            self.assertEqual(variants['2536285301']['currentAvailability'], 'out_of_stock')

            variant_id = variants['2795983513']['id']
            tracked = await self.client.patch(f'/api/cards/{card_id}/variant-tracking',
                json={'enabled': True, 'variantId': variant_id})
            self.assertEqual(tracked.status_code, 200, tracked.text)
            fetch.reset_mock()
            args = price_cli.build_parser().parse_args(['collect', '--card-id', str(card_id)])
            with patch.object(price_cli, '_build_connectors', return_value=registry), redirect_stdout(io.StringIO()):
                self.assertEqual(await price_cli._execute(args, self.db), 0)
            self.assertEqual({call.args[0] for call in fetch.await_args_list}, {COAT, '2795983513'})
            self.assertEqual(fetch.await_count, 2)
