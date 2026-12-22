"""Durable targets, owned execution, recovery and retries."""
from dataclasses import replace
from datetime import datetime
import json
from uuid import uuid4

from sqlalchemy import func, select, text
from sqlalchemy.orm import undefer, defer
from ...domain.diagnostics import bounded_error, MAX_ERRORS

from ...domain.models import RunLease, LeaseLost, StopRequested, TrackedCard
from ...domain.collection_policy import CollectionPolicy
from ...domain.errors import NoCards
from ...ports.runs import Clock
from marketplace_connector.domain.models import Availability, MarketplaceCard
from marketplace_connector.serialization.product_json import card_to_dict
from .database import AsyncDatabase
from .models import CollectionRunRecord, CollectionRunTargetRecord, MarketplaceCardRecord, PriceHistoryRecord, CardVariantRecord
from .repository_common import _RUN_CREATION_LOCK, _tracked_card, _run
from .variant_membership import YANDEX_MEMBERSHIP_LOCK, yandex_owner, yandex_ownership_conflict, OZON_MEMBERSHIP_LOCK, MAX_OZON_VARIANTS, ozon_owner, ownership_conflict

_DIAGNOSTIC_LOCK = text('SELECT pg_advisory_xact_lock_shared(578612392)')
_DIAGNOSTIC_CREATION_LOCK = text('SELECT pg_advisory_xact_lock(578612392)')
ACTIVE = ('running', 'waiting_for_user', 'stopping')
RETRY_STATUSES = ('failed', 'pending', 'unknown')


class RunRepository:
    def __init__(self, database: AsyncDatabase, policy: CollectionPolicy, clock: Clock):
        self._database = database
        self._policy = policy
        self._clock = clock

    async def save_result(self, lease, card: TrackedCard, snapshot: MarketplaceCard) -> None:
        price = snapshot.price
        availability = snapshot.availability.value
        async with self._database.session() as session, session.begin():
            if card.ref.marketplace == 'ozon':
                await session.execute(OZON_MEMBERSHIP_LOCK)
            if card.ref.marketplace == 'yandex-market':
                await session.execute(YANDEX_MEMBERSHIP_LOCK)
            if not await self._begin_result(session, lease, card.variant_id, 'succeeded'):
                return
            if (snapshot.ref.marketplace, snapshot.ref.external_id) != (card.ref.marketplace, card.ref.external_id):
                raise ValueError("Коннектор вернул другую карточку")
            card_record = await session.get(MarketplaceCardRecord, card.id, with_for_update=True)
            variant = await session.get(CardVariantRecord, card.variant_id)
            if card_record is None or variant is None or variant.card_id != card.id:
                raise LookupError(f"Вариант не найден: {card.variant_id}")
            if (card.ref.marketplace in ('aliexpress', 'wildberries') and ':' not in card.ref.external_id
                    and snapshot.availability != Availability.NOT_FOUND):
                if not snapshot.variants:
                    raise ValueError('Ответ товара не содержит вариантов для отслеживания')
                await self._discover_variants(session, lease, card_record, snapshot, initial=True)
                card_record.updated_at = self._clock()
                # Discovery is not a price observation. Keep pre-SKU history and identity intact.
                return
            latest = await session.scalar(select(PriceHistoryRecord).options(defer(PriceHistoryRecord.snapshot)).where(PriceHistoryRecord.variant_id == variant.id)
                .order_by(PriceHistoryRecord.observed_at.desc(), PriceHistoryRecord.id.desc()).limit(1))
            if not variant.product_title or not variant.product_title.strip():
                variant.product_title = snapshot.title
            own = next((v for v in snapshot.variants if v.ref == snapshot.ref), None)
            if own is not None:
                variant.title = own.title
                variant.options = dict(own.options)
            variant.image_url = snapshot.image_url or (own.image_url if own else None) or variant.image_url
            card_record.updated_at = self._clock()
            variant.updated_at = snapshot.collected_at
            if snapshot.url:
                variant.url = snapshot.url
            discovery_errors = []
            if card.ref.marketplace in ('ozon', 'aliexpress', 'wildberries', 'yandex-market'):
                discovery_errors = await self._discover_variants(session, lease, card_record, snapshot)
            if latest is None or (latest.price, latest.availability) != (price, availability):
                session.add(PriceHistoryRecord(card_id=card.id, variant_id=variant.id,
                    collection_run_id=lease.run_id, price=price, availability=availability,
                    observed_at=snapshot.collected_at, snapshot=card_to_dict(snapshot)))
            if discovery_errors:
                # The exact price is valid even when family discovery is incomplete.
                # Keep it durable, but expose the failed discovery on this target.
                await session.execute(text("UPDATE collection_run_targets SET status='failed' WHERE run_id=:run AND variant_id=:variant"),
                                      {'run': lease.run_id, 'variant': variant.id})
                await session.execute(text('UPDATE collection_runs SET success_count=success_count-1, failure_count=failure_count+1 WHERE id=:run'),
                                      {'run': lease.run_id})
                await self._append_error(session, lease.run_id, {'cardId': card.id, 'variantId': variant.id,
                    'marketplace': card.ref.marketplace, 'externalId': card.ref.external_id,
                    'at': snapshot.collected_at.isoformat(), 'type': 'VariantDiscoveryIncomplete',
                    'message': '; '.join(discovery_errors), 'traceback': ''})

    async def _discover_variants(self, session, lease, product, snapshot, *, initial=False):
        from marketplace_connector.application.card_identity import validate_variant_identity

        run = await session.get(CollectionRunRecord, lease.run_id)
        ozon = product.marketplace == 'ozon'
        yandex = product.marketplace == 'yandex-market'
        family = ozon or yandex
        if family and run.retry_of_run_id is not None:
            return []
        errors = []
        if family and snapshot.extensions.get('variant_discovery_error'):
            errors.append(str(snapshot.extensions['variant_discovery_error']))
        known = {v.external_id: v for v in (await session.scalars(
            select(CardVariantRecord).where(CardVariantRecord.card_id == product.id))).all()}
        target_ids = set((await session.scalars(select(CollectionRunTargetRecord.variant_id).where(
            CollectionRunTargetRecord.run_id == lease.run_id,
            CollectionRunTargetRecord.card_id == product.id))).all())
        discovered = []
        new_refs = set()
        for candidate in snapshot.variants:
            if candidate.ref.marketplace != product.marketplace:
                raise ValueError('Коннектор вернул вариант другого товара')
            ref, url = validate_variant_identity(product.marketplace, product.external_id, candidate.ref.external_id, candidate.url)
            if not family and ':' not in ref:
                raise ValueError('Обнаруженный вариант не содержит код варианта')
            if ozon:
                owner = await ozon_owner(session, ref) if ref not in known else product.id
                if owner is not None and owner != product.id:
                    errors.append(ownership_conflict(ref, owner, product.id))
                    continue
                if ref not in known and len(known) >= MAX_OZON_VARIANTS:
                    message = f'Обход Ozon неполон: достигнут предел {MAX_OZON_VARIANTS} SKU; запустите новый обычный сбор после проверки состава товара'
                    if message not in errors:
                        errors.append(message)
                    continue
            if yandex:
                owner = await yandex_owner(session, ref) if ref not in known else product.id
                if owner is not None and owner != product.id:
                    errors.append(yandex_ownership_conflict(ref, owner, product.id))
                    continue
            variant = known.get(ref)
            if variant is None:
                variant = CardVariantRecord(card_id=product.id, marketplace=product.marketplace, external_id=ref, url=url)
                session.add(variant)
                known[ref] = variant
                new_refs.add(ref)
            # A neighbouring aspect only describes part of the SKU. Never
            # overwrite an already collected SKU's exact parameters or image.
            if not ozon or variant.updated_at is None:
                variant.title = candidate.title
                variant.image_url = candidate.image_url or variant.image_url
                variant.options = dict(candidate.options)
            if not variant.url:
                variant.url = url
            discovered.append(variant)
        await session.flush()
        if initial:
            primary = await session.get(CardVariantRecord, product.primary_variant_id)
            if primary is None or ':' not in primary.external_id:
                if primary is not None and primary.product_title and not discovered[0].product_title:
                    discovered[0].product_title = primary.product_title
                product.primary_variant_id = discovered[0].id
        # Retrying failed discovery must expand its SKU targets; ordinary SKU retries stay exact.
        new_targets = [v for v in discovered if v.id not in target_ids
                       and (run.discover_all or (yandex and v.external_id in new_refs) or (initial and v.id == product.primary_variant_id))]
        if run.retry_of_run_id is not None and not initial:
            new_targets = []
        if new_targets:
            position = await session.scalar(select(func.coalesce(func.max(CollectionRunTargetRecord.position), -1))
                .where(CollectionRunTargetRecord.run_id == lease.run_id))
            session.add_all([CollectionRunTargetRecord(run_id=lease.run_id, card_id=product.id,
                variant_id=v.id, position=position + index + 1) for index, v in enumerate(new_targets)])
            await session.execute(text('UPDATE collection_runs SET total_count=total_count+:count WHERE id=:id'),
                                  {'count': len(new_targets), 'id': lease.run_id})
            await session.flush()
        return errors

    async def _create_run(self, session, cards, *, card_id=None, full=False, owner=None, retry_of=None, now=None, discover_all=False):
        await session.execute(_DIAGNOSTIC_CREATION_LOCK)
        # All creators already own the exclusive creation lock. Expiry and the
        # new record commit together; old writers take its shared counterpart.
        await session.execute(text("UPDATE collection_runs SET errors='[]'::jsonb, diagnostics_status='expired' WHERE diagnostics_status <> 'expired'"))
        record = CollectionRunRecord(status='running' if owner else 'queued', total_count=len(cards),
            requested_card_id=card_id, is_full_collection=full, retry_of_run_id=retry_of, discover_all=discover_all,
            worker_id=owner, heartbeat_at=self._clock() if owner else None,
            targets_complete=True, started_at=now or self._clock())
        session.add(record)
        await session.flush()
        session.add_all([CollectionRunTargetRecord(run_id=record.id, card_id=c.id, variant_id=c.variant_id, position=i)
                         for i, c in enumerate(cards)])
        await session.flush()
        return _run(record)

    async def _select_targets(self, session, card_id=None, *, discover_all=False):
        query = select(MarketplaceCardRecord, CardVariantRecord).join(CardVariantRecord, CardVariantRecord.card_id == MarketplaceCardRecord.id)
        if card_id is not None:
            query = query.where(MarketplaceCardRecord.id == card_id)
        rows = (await session.execute(query.order_by(MarketplaceCardRecord.marketplace, MarketplaceCardRecord.id, CardVariantRecord.id)
                                      .with_for_update(read=True, of=MarketplaceCardRecord))).all()
        exact_products = {c.id for c, v in rows if c.marketplace in ('aliexpress', 'wildberries') and ':' in v.external_id}
        cards = [_tracked_card(c, v, for_collection=True) for c, v in rows if (c.id not in exact_products or ':' in v.external_id or v.id == c.primary_variant_id)
                 and (discover_all or v.id == c.primary_variant_id or v.tracking_enabled)]
        if not cards:
            if card_id is not None:
                raise LookupError(f'Карточка не найдена: {card_id}')
            raise NoCards('Нет карточек для сбора')
        return cards

    async def enqueue_initial(self, session, card_id):
        return await self._create_run(session, await self._select_targets(session, card_id, discover_all=True),
                                      card_id=card_id, discover_all=True)

    async def create_queued_run(self, card_id=None, *, discover_all=False):
        async with self._database.session() as s, s.begin():
            await s.execute(_RUN_CREATION_LOCK)
            await s.execute(_DIAGNOSTIC_CREATION_LOCK)
            return await self._create_run(s, await self._select_targets(s, card_id, discover_all=discover_all),
                                          card_id=card_id, full=card_id is None, discover_all=discover_all)

    async def start_direct_run(self, card_id=None):
        await self.fail_stale_runs()
        async with self._database.session() as s, s.begin():
            await s.execute(_RUN_CREATION_LOCK)
            await s.execute(_DIAGNOSTIC_CREATION_LOCK)
            return await self._create_run(s, await self._select_targets(s, card_id), card_id=card_id,
                                          full=card_id is None, owner=uuid4().hex)

    async def create_due_run(self, now=None):
        async with self._database.session() as s, s.begin():
            await s.execute(_RUN_CREATION_LOCK)
            await s.execute(_DIAGNOSTIC_CREATION_LOCK)
            now = now or self._clock()
            if await s.scalar(select(CollectionRunRecord.id).where(
                CollectionRunRecord.status.in_(('queued', *ACTIVE))).limit(1)) is not None:
                return None
            last = await s.scalar(select(func.max(CollectionRunRecord.started_at)).where(
                CollectionRunRecord.is_full_collection.is_(True)))
            if not self._policy.full_collection_due(now=now, last_started_at=last, has_active=False):
                return None
            try:
                cards = await self._select_targets(s)
            except NoCards:
                return None
            return await self._create_run(s, cards, full=True, now=now)

    def _retry_targets(self, source_id):
        return select(MarketplaceCardRecord, CardVariantRecord).join(CardVariantRecord,
            CardVariantRecord.card_id == MarketplaceCardRecord.id).join(CollectionRunTargetRecord,
            CollectionRunTargetRecord.variant_id == CardVariantRecord.id).where(
            CollectionRunTargetRecord.run_id == source_id,
            CollectionRunTargetRecord.status.in_(RETRY_STATUSES))

    async def create_retry_run(self, source_run_id):
        async with self._database.session() as s, s.begin():
            await s.execute(_RUN_CREATION_LOCK)
            await s.execute(_DIAGNOSTIC_CREATION_LOCK)
            source = await s.get(CollectionRunRecord, source_run_id, with_for_update=True)
            if source is None:
                raise LookupError('Запуск не найден')
            if source.status not in ('failed', 'completed_with_errors', 'cancelled'):
                raise ValueError('Повтор доступен после ошибки или остановки')
            if await s.scalar(select(CollectionRunRecord.id).where(CollectionRunRecord.retry_of_run_id == source_run_id).limit(1)):
                raise ValueError('Повтор для этого запуска уже создан')
            rows = (await s.execute(self._retry_targets(source_run_id).order_by(CollectionRunTargetRecord.position)
                                    .with_for_update(read=True, of=MarketplaceCardRecord))).all()
            cards = [_tracked_card(c, v, for_collection=True) for c, v in rows]
            if not cards:
                raise ValueError('Нет доступных карточек для повтора')
            return await self._create_run(s, cards, retry_of=source_run_id, discover_all=source.discover_all)

    async def cards_for_run(self, run_id, pending_only=False):
        async with self._database.session() as s:
            query = select(MarketplaceCardRecord, CardVariantRecord).join(CardVariantRecord,
                CardVariantRecord.card_id == MarketplaceCardRecord.id).join(CollectionRunTargetRecord,
                CollectionRunTargetRecord.variant_id == CardVariantRecord.id).where(
                CollectionRunTargetRecord.run_id == run_id)
            if pending_only:
                query = query.where(CollectionRunTargetRecord.status == 'pending')
            rows = (await s.execute(query.order_by(CollectionRunTargetRecord.position))).all()
            return [_tracked_card(c, v, for_collection=True) for c, v in rows]

    async def claim_next_run(self):
        async with self._database.session() as s, s.begin():
            record = await s.scalar(select(CollectionRunRecord).where(CollectionRunRecord.status == 'queued')
                .order_by(CollectionRunRecord.started_at, CollectionRunRecord.id).with_for_update(skip_locked=True).limit(1))
            if record is None:
                return None
            record.status = 'running'
            record.worker_id = uuid4().hex
            record.heartbeat_at = self._clock()
            await s.flush()
            return _run(record)

    async def _locked_run(self, session, lease: RunLease, *, allow_stopping=False):
        record = await session.get(CollectionRunRecord, lease.run_id, with_for_update=True)
        if record is None or record.status not in ACTIVE or record.worker_id != lease.owner_token:
            raise LeaseLost(f'Владение запуском {lease.run_id} потеряно')
        if record.status == 'stopping' and not allow_stopping:
            raise StopRequested()
        record.heartbeat_at = self._clock()
        return record

    async def set_run_current(self, lease, card):
        async with self._database.session() as s, s.begin():
            record = await self._locked_run(s, lease)
            target = await s.get(CollectionRunTargetRecord, (lease.run_id, card.variant_id))
            if target is None:
                raise ValueError('Карточка не входит в запуск')
            record.current_card_id, record.current_marketplace, record.current_external_id = card.id, card.ref.marketplace, card.ref.external_id

    async def _begin_result(self, session, lease, variant_id, status, error=None):
        # Creation locks cards before expiring the old run; all result writers
        # take the shared guard first to keep that path out of run/card deadlocks.
        await session.execute(_DIAGNOSTIC_LOCK)
        # Lock order is explicit: shared creation guard, owned run -> pending target -> card (in save_result).
        # Updating target, counters and heartbeat together avoids extra round trips.
        row = (await session.execute(text("""
            WITH owned AS MATERIALIZED (
                SELECT id, status FROM collection_runs WHERE id=:run_id AND worker_id=:owner
                  AND status IN ('running','waiting_for_user','stopping') FOR UPDATE
            ), changed AS (
                UPDATE collection_run_targets SET status=:status
                WHERE run_id=(SELECT id FROM owned) AND variant_id=:variant_id AND status='pending'
                  AND (SELECT status FROM owned)<>'stopping'
                RETURNING variant_id
            ), progress AS (
                UPDATE collection_runs SET heartbeat_at=now(),
                  success_count=success_count+CASE WHEN :status='succeeded' THEN (SELECT count(*) FROM changed) ELSE 0 END,
                  failure_count=failure_count+CASE WHEN :status='failed' THEN (SELECT count(*) FROM changed) ELSE 0 END
                WHERE id=(SELECT id FROM owned) AND (SELECT status FROM owned)<>'stopping' RETURNING id
            )
            SELECT (SELECT status FROM owned) AS run_status, EXISTS(SELECT 1 FROM owned) AS owned,
                   EXISTS(SELECT 1 FROM changed) AS changed,
                   EXISTS(SELECT 1 FROM collection_run_targets WHERE run_id=:run_id AND variant_id=:variant_id) AS target_exists
        """), {'run_id': lease.run_id, 'owner': lease.owner_token, 'variant_id': variant_id,
                'status': status})).one()
        if not row.owned:
            raise LeaseLost(f'Владение запуском {lease.run_id} потеряно')
        if row.run_status == 'stopping':
            raise StopRequested()
        if not row.target_exists:
            raise ValueError('Карточка не входит в запуск')
        if row.changed and error is not None:
            await self._append_error(session, lease.run_id, error)
        return row.changed

    async def _append_error(self, session, run_id, error, *, general=False):
        payload, shortened = bounded_error(error)
        await session.execute(text("""
            UPDATE collection_runs SET
              errors=CASE
                WHEN jsonb_array_length(errors)<:max_errors THEN errors || CAST(:error AS jsonb)
                WHEN :general THEN (SELECT coalesce(jsonb_agg(value ORDER BY ord), '[]'::jsonb)
                  FROM jsonb_array_elements(errors) WITH ORDINALITY AS e(value,ord) WHERE ord<=:reserved) || CAST(:error AS jsonb)
                ELSE errors END,
              diagnostics_status=CASE WHEN :shortened OR jsonb_array_length(errors)>=:max_errors
                OR diagnostics_status='limited' THEN 'limited' ELSE 'complete' END
            WHERE id=:run_id AND diagnostics_status<>'expired'
              AND (diagnostics_status<>'limited' OR jsonb_array_length(errors)<:max_errors OR :general)
        """), {'run_id': run_id, 'error': json.dumps([payload], ensure_ascii=False),
                 'shortened': shortened, 'general': general, 'max_errors': MAX_ERRORS, 'reserved': MAX_ERRORS-1})

    async def record_card_error(self, lease, card, error):
        async with self._database.session() as s, s.begin():
            await self._begin_result(s, lease, card.variant_id, 'failed', error)

    async def touch_run(self, lease):
        try:
            async with self._database.session() as s, s.begin():
                record = await self._locked_run(s, lease, allow_stopping=True)
                stopping = record.status == 'stopping'
            if stopping:
                raise StopRequested()
            return True
        except LeaseLost:
            return False

    def _finish(self, record, status):
        record.status = status
        record.finished_at = self._clock()
        record.current_card_id = record.current_marketplace = record.current_external_id = None
        record.challenge_type = record.challenge_message = None
        record.worker_id = record.heartbeat_at = None

    async def fail_stale_runs(self, older_than: datetime | None = None):
        older_than = older_than if older_than is not None else self._policy.stale_cutoff(self._clock())
        async with self._database.session() as s, s.begin():
            await s.execute(_DIAGNOSTIC_LOCK)
            rows = (await s.scalars(select(CollectionRunRecord).where(CollectionRunRecord.status.in_(ACTIVE),
                func.coalesce(CollectionRunRecord.heartbeat_at, CollectionRunRecord.started_at) < older_than)
                .with_for_update(skip_locked=True))).all()
            for record in rows:
                if record.diagnostics_status != 'expired':
                    await self._append_error(s, record.id, {'cardId': None, 'marketplace': None, 'externalId': None,
                        'at': self._clock().isoformat(), 'type': 'WorkerStopped',
                        'message': 'Исполнитель перестал отвечать', 'traceback': ''}, general=True)
                self._finish(record, 'failed')
            return len(rows)

    async def stop_run(self, run_id):
        async with self._database.session() as s, s.begin():
            record = await s.get(CollectionRunRecord, run_id, with_for_update=True)
            if record is None:
                return None
            if record.status == 'queued' and record.worker_id is None:
                self._finish(record, 'cancelled')
            elif record.status in ('running', 'waiting_for_user'):
                record.status = 'stopping'
                record.challenge_type = record.challenge_message = None
            await s.flush()
            return (await self._run_views(s, [record]))[0]

    async def cancel_run(self, lease):
        async with self._database.session() as s, s.begin():
            record = await self._locked_run(s, lease, allow_stopping=True)
            if record.status != 'stopping':
                raise ValueError('Остановка не запрошена')
            self._finish(record, 'cancelled')
            await s.flush()
            return _run(record)

    async def set_run_waiting(self, lease, challenge_type, message):
        async with self._database.session() as s, s.begin():
            record = await self._locked_run(s, lease)
            record.status, record.challenge_type, record.challenge_message = 'waiting_for_user', challenge_type, message

    async def continue_run(self, run_id):
        async with self._database.session() as s, s.begin():
            record = await s.get(CollectionRunRecord, run_id, with_for_update=True)
            if record is None:
                return None
            if (record.status != 'waiting_for_user' or not record.worker_id or
                not record.heartbeat_at or self._policy.is_stale(now=self._clock(),
                    heartbeat_at=record.heartbeat_at, started_at=record.started_at)):
                raise ValueError('Запуск не ожидает действий действующего исполнителя')
            record.status, record.challenge_type, record.challenge_message = 'running', None, None
            return _run(record)

    async def get_owned_status(self, lease):
        async with self._database.session() as s, s.begin():
            return (await self._locked_run(s, lease, allow_stopping=True)).status

    async def finish_run(self, lease):
        async with self._database.session() as s, s.begin():
            record = await self._locked_run(s, lease)
            if not record.targets_complete or record.success_count+record.failure_count != record.total_count:
                raise ValueError('Не все цели запуска обработаны')
            self._finish(record, 'completed_with_errors' if record.failure_count else 'completed')
            await s.flush()
            return _run(record)

    async def fail_run(self, lease, error):
        async with self._database.session() as s, s.begin():
            await s.execute(_DIAGNOSTIC_LOCK)
            record = await self._locked_run(s, lease, allow_stopping=True)
            await self._append_error(s, record.id, error, general=True)
            self._finish(record, 'failed')

    async def _run_views(self, session, records, *, include_errors=False):
        ids = [r.id for r in records if r.status in ('failed', 'completed_with_errors', 'cancelled')]
        counts = {}
        if ids:
            children = select(CollectionRunRecord.retry_of_run_id).where(CollectionRunRecord.retry_of_run_id.is_not(None))
            rows = await session.execute(select(CollectionRunTargetRecord.run_id, func.count()).join(
                MarketplaceCardRecord, MarketplaceCardRecord.id == CollectionRunTargetRecord.card_id).where(
                CollectionRunTargetRecord.run_id.in_(ids), CollectionRunTargetRecord.status.in_(RETRY_STATUSES),
                CollectionRunTargetRecord.run_id.notin_(children)).group_by(CollectionRunTargetRecord.run_id))
            counts = dict(rows.all())
        return [replace(_run(r, errors=r.errors if include_errors else ()), retryable_count=counts.get(r.id, 0)) for r in records]

    async def get_run(self, run_id, include_errors=True):
        async with self._database.session() as s:
            statement = select(CollectionRunRecord).where(CollectionRunRecord.id == run_id)
            if include_errors:
                statement = statement.options(undefer(CollectionRunRecord.errors))
            record = await s.scalar(statement)
            return (await self._run_views(s, [record], include_errors=include_errors))[0] if record else None

    async def list_runs(self, page=1, page_size=50):
        async with self._database.session() as s:
            rows = (await s.scalars(select(CollectionRunRecord).order_by(CollectionRunRecord.started_at.desc(),
                CollectionRunRecord.id.desc()).offset((page-1)*page_size).limit(page_size))).all()
            return await self._run_views(s, rows)

    async def get_last_run(self):
        runs = await self.list_runs(page_size=1)
        if not runs:
            return None
        record = runs[0]
        return {key: getattr(record, key) for key in ('id','status','started_at','finished_at','total_count','success_count','failure_count')}
