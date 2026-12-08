"""Materialize catalog inputs under one read-only PostgreSQL snapshot."""
from sqlalchemy import or_, select
from datetime import datetime, timezone
from .purchase_repository import settings_view
from ...application.catalog_models import CatalogInputs, CatalogCardInput, CatalogPriceVariant, CardMetrics, GroupMetadata
from ...domain.models import TrackedCardOverview
from .database import AsyncDatabase
from .models import CardVariantRecord, MarketplaceCardRecord, PriceHistoryRecord, ProductGroupRecord, PurchaseSettingsRecord
from .repository_common import _tracked_card
from .queries import card_price_metric_rows, latest_variant_observation_id, overview_statement


class PostgresCatalogReader:
    def __init__(self, database: AsyncDatabase):
        self._database = database

    async def read_catalog(self) -> CatalogInputs:
        async with self._database.session() as session, session.begin():
            await session.connection(execution_options={
                'isolation_level': 'REPEATABLE READ', 'postgresql_readonly': True})
            as_of = datetime.now(timezone.utc)
            settings = settings_view(await session.get(PurchaseSettingsRecord, 1))
            groups = (await session.scalars(select(ProductGroupRecord).order_by(ProductGroupRecord.id))).all()
            rows = (await session.execute(overview_statement().order_by(
                MarketplaceCardRecord.deals_enabled.desc(), MarketplaceCardRecord.id))).all()
            metrics = {metric.id: metric for metric in await card_price_metric_rows(session, as_of)}
            tracked_variant_prices = (
                await self._tracked_variant_prices(session) if any(record.show_lowest_unit_price for record, *_ in rows) else {}
            )
            return CatalogInputs(settings=settings, evaluated_at=as_of, tracked_variant_prices=tracked_variant_prices,
                cards=tuple(CatalogCardInput(
                    overview=TrackedCardOverview(_tracked_card(record, variant, last_collected_at=variant.updated_at if variant else None), latest.price if latest else None,
                        latest.availability if latest else None, latest.observed_at if latest else None),
                    metrics=CardMetrics(metrics[record.id].minimum_price, metrics[record.id].average_price,
                                        metrics[record.id].baseline_days, metrics[record.id].maximum_price,
                                        metrics[record.id].history_started_at),
                    last_collection_run_id=latest.collection_run_id if latest else None,
                ) for record, latest, variant in rows),
                groups=tuple(GroupMetadata(group.id, group.name, tuple(group.tags)) for group in groups),
            )

    @staticmethod
    async def _tracked_variant_prices(session) -> dict[int, list[CatalogPriceVariant]]:
        rows = await session.execute(
            select(CardVariantRecord.card_id, CardVariantRecord.id, CardVariantRecord.quantity,
                   CardVariantRecord.updated_at, PriceHistoryRecord.price, PriceHistoryRecord.availability)
            .join(MarketplaceCardRecord, MarketplaceCardRecord.id == CardVariantRecord.card_id)
            .join(PriceHistoryRecord, PriceHistoryRecord.id == latest_variant_observation_id())
            .where(
                MarketplaceCardRecord.show_lowest_unit_price.is_(True),
                CardVariantRecord.tracking_enabled.is_(True),
                CardVariantRecord.id != MarketplaceCardRecord.primary_variant_id,
                PriceHistoryRecord.price.is_not(None),
                or_(MarketplaceCardRecord.marketplace.not_in(('wildberries', 'aliexpress')),
                    CardVariantRecord.external_id.contains(':')),
            )
        )
        prices: dict[int, list[CatalogPriceVariant]] = {}
        for card_id, variant_id, quantity, collected_at, price, availability in rows:
            prices.setdefault(card_id, []).append({
                'variant_id': variant_id,
                'current_price': price,
                'quantity': quantity,
                'current_availability': availability,
                'last_collected_at': collected_at,
            })
        return prices
