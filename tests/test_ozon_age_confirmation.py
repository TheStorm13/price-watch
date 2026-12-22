"""Age-gated storefront responses and exact price history."""
import io
import json
import os
import unittest
from contextlib import asynccontextmanager, redirect_stdout
from unittest.mock import AsyncMock, patch

from marketplace_connector.application.product_service import ConnectorRegistry
from marketplace_connector.connectors.ozon import AsyncOzonClient, OzonConnector, cli
from marketplace_connector.domain.errors import AgeConfirmationRequired
from price_watch.application.run_executor import RunExecutor
from tests import test_product_variants as support

SKU = '123'
MODAL = 'userAdultModal-1'
PAGE_INFO = {'pageType': 'pdp', 'url': f'/product/{SKU}/', 'analyticsInfo': {'sku': SKU}}
AGE_SCREEN = json.dumps({
    'pageInfo': PAGE_INFO,
    'widgetStates': {MODAL: '{}'},
    'seo': {'title': 'Тестовый товар'},
})


def product(price):
    return json.dumps({'pageInfo': PAGE_INFO, 'widgetStates': {
        MODAL: {},
        'webProductHeading-1': {'title': 'Тестовый товар'},
        'webPrice-1': {'cardPrice': price, 'isAvailable': True},
    }})


@asynccontextmanager
async def fixture_client(*responses):
    client = AsyncOzonClient('/tmp/unused-profile')
    transport = AsyncMock()
    transport.fetch.side_effect = responses

    @asynccontextmanager
    async def session():
        yield transport

    with patch.object(client, '_request_session', session), patch.object(client, 'collection_session', session):
        yield client, transport.fetch


class OzonAgeConfirmationTests(unittest.IsolatedAsyncioTestCase):
    async def test_numeric_cli_reports_age_confirmation_after_one_fetch(self):
        async with fixture_client(AGE_SCREEN) as (client, fetch):
            with patch.dict(os.environ, {}, clear=True), patch.object(cli, 'AsyncOzonClient', return_value=client):
                with self.assertRaisesRegex(AgeConfirmationRequired, 'требует подтверждения возраста'):
                    await cli._run(cli.build_parser().parse_args([SKU]))
            fetch.assert_awaited_once_with(SKU)

    async def test_numeric_raw_returns_the_original_screen(self):
        async with fixture_client(AGE_SCREEN) as (client, fetch):
            output = io.StringIO()
            with patch.dict(os.environ, {}, clear=True), patch.object(
                cli, 'AsyncOzonClient', return_value=client
            ), redirect_stdout(output):
                self.assertEqual(await cli._run(cli.build_parser().parse_args([SKU, '--raw'])), 0)
            self.assertEqual(output.getvalue(), AGE_SCREEN + '\n')
            fetch.assert_awaited_once_with(SKU)

    async def test_modal_alongside_product_widgets_does_not_hide_exact_price(self):
        async with fixture_client(product(127)) as (client, _):
            card = await OzonConnector(client).get_product(SKU)
        self.assertEqual(card.price, 127)


@unittest.skipUnless(os.environ.get('TEST_DATABASE_URL'), 'requires disposable TEST_DATABASE_URL')
class OzonAgeConfirmationCollectionTests(unittest.IsolatedAsyncioTestCase):
    automatic_initial_refresh = True
    asyncSetUp = support.ProductVariantTests.asyncSetUp
    asyncTearDown = support.ProductVariantTests.asyncTearDown

    async def test_collection_keeps_history_until_an_exact_response_is_available(self):
        added = await self.client.post('/api/cards', json={'marketplace': 'ozon', 'externalId': SKU})
        self.assertEqual(added.status_code, 201, added.text)
        card_id = added.json()['id']
        chart_url = f'/api/cards/{card_id}/chart'

        async with fixture_client(product(127), AGE_SCREEN, product(119)) as (client, fetch):
            async def factory(run):
                return ConnectorRegistry([OzonConnector(client)])

            executor = RunExecutor(self.stores.runs, factory)
            initial = await executor.execute(await self.stores.runs.claim_next_run())
            self.assertEqual(initial.success_count, 1)
            original = (await self.client.get(chart_url)).json()
            self.assertEqual(len(original['points']), 1)

            blocked = await executor.collect(card_id)
            self.assertEqual((blocked.success_count, blocked.failure_count), (0, 1))
            self.assertEqual(fetch.await_count, 2)
            run = await self.stores.runs.get_run(blocked.run_id)
            self.assertEqual(run.errors[0]['type'], 'AgeConfirmationRequired')
            self.assertIn('подтверждения возраста', run.errors[0]['message'])
            self.assertEqual((await self.client.get(chart_url)).json(), original)

            resumed = await executor.collect(card_id)
            self.assertEqual(resumed.success_count, 1)
            points = (await self.client.get(chart_url)).json()['points']
            self.assertEqual(len(points), 2)
            self.assertIn(original['points'][0], points)
