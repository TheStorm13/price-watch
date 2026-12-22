# Архитектура price-watch

Этот обзор описывает поведение, подтверждённое исходным кодом. Он не подтверждает
успешный запуск приложения, работу текущего ответа Ozon или состояние пользовательской
базы. Практические команды и диагностика находятся в [руководстве](../guide/README.md),
предложения по развитию — в [backlog](../../backlog/tasks).

## Режимы и процессы

| Режим | Точка входа | Процессы и хранилище |
| --- | --- | --- |
| Desktop | `./price-watch`, `frontend/src-tauri/src/lib.rs` | Tauri с React; локальные PostgreSQL, Xvfb, FastAPI и Python worker; системный Chrome открывается для ручной работы или сбора |
| Browser E2E fixture | `npm --prefix frontend run dev:e2e` | Mock API в браузере; PostgreSQL и Ozon не используются |
| API и worker без UI | `main.py api`, `main.py worker` | Используют заданный `DATABASE_URL`; API обслуживает desktop и CLI |
| Прямой сбор CLI | `main.py collect` | CLI сам вызывает сервис сбора и пишет в PostgreSQL, не ожидая worker |
| JSON одного товара | `main.py <числовой артикул>` | Ozon → нормализованный JSON (или исходный ответ с `--raw`); `DATABASE_URL` не нужен |

`main.py` импортирует оба CLI до выбора режима. Поэтому JSON-режиму не нужна база,
но нужен установленный набор Python-пакетов, импортируемый CLI анализатора.

В desktop Rust запускает и контролирует службы независимо от загрузки React;
`ensure_services` отдаёт интерфейсу текущее подключение и позволяет повторить
запуск после ошибки. Rust проверяет системные программы, создаёт или открывает
локальный кластер PostgreSQL в каталоге XDG,
проверяет его основную версию, создаёт резервную копию, поднимает Xvfb и API,
затем запускает worker. API слушает свободный порт `127.0.0.1`; Tauri передаёт
интерфейсу адрес и токен сессии и обновляет их после перезапуска API. UI обращается к API по HTTP с заголовком
`X-Price-Watch-Token`. Проверка токена в FastAPI включается, когда токен задан.
При штатном выходе Tauri останавливает дочерние процессы и создаёт ещё одну
резервную копию. Эти службы работают, пока открыт desktop-процесс.

Источники: `frontend/src/app/App.tsx`, `frontend/src/api/client.ts`,
`frontend/src-tauri/src/lib.rs`, `frontend/src-tauri/src/native_services.rs`,
`price_watch/api/app.py`, `main.py`.

## Прокрутка каталога

Список и плитки используют `CatalogResults` и `useVirtualRows`: свыше 40
логических строк (100 для списка без горизонтального переполнения) отображается
только видимая область с overscan=4 и закреплением
владельца фокуса/меню. Малые коллекции имеют естественный layout без scroll observers
виртуализатора. Виртуальное окно списка округляется наружу до блоков из четырёх
строк, чтобы реже менять DOM таблицы (добавляется до шести строк).
Обновления видимой области не принуждают React к `flushSync`;
ключи и оценки размеров сохраняют ссылки между обновлениями прокрутки.
Правые столбцы таблицы закрепляются только при горизонтальном переполнении:
`ResizeObserver` следит за шириной таблицы и её контейнера. При полном размещении
таблицы sticky выключен, чтобы не оплачивать его отрисовку при вертикальном scroll.
Выбор карточек, группы и сохранение позиции не зависят от текущего окна DOM.
При Linux setup main WebView отключает `PreferPageRenderingUpdatesNear60FPS`
через публичный feature API WebKitGTK >=2.42 с проверкой применённого значения.
Это снимает предпочтение 60 FPS; частота определяется экраном и фактической
нагрузкой. Другие ограничения скрытых страниц и настройки мониторов сохраняются.
Тонкий C bridge находится в `frontend/src-tauri/src/webview_settings.rs`, поскольку
текущие Rust bindings ещё не содержат этого API.

## Путь сбора

```mermaid
flowchart LR
    UI[React] -->|POST /api/runs| API[FastAPI]
    API -->|queued| DB[(PostgreSQL)]
    Worker[Python worker] -->|claim / heartbeat| DB
    Worker --> Runner[RunExecutor]
    CLI[Прямой collect] --> Runner
    Runner --> Service[CollectionService]
    Service --> Connector[OzonConnector, AliExpressConnector и WildberriesConnector]
    Connector --> Chrome[Chrome + Playwright CDP]
    Chrome --> Ozon[Ozon composer JSON]
    Chrome --> Ali[AliExpress productData]
    Chrome --> WB[Wildberries runtime detail]
    Service -->|снимок и результат| DB
    UI -->|опрос /api/runs| API
```

API фиксирует состав запуска в `collection_run_targets` при постановке в очередь.
Worker атомарно забирает `queued` через `FOR UPDATE SKIP LOCKED`, обновляет
heartbeat каждые пять секунд и при следующем цикле помечает зависшие
`running` или `waiting_for_user` как `failed`. При работающем worker раз в
минуту проверяется необходимость полного сбора: срок — 6 часов от начала
последнего полного запуска; активный запуск не дублируется. При включённом
фоновом режиме Tauri запускается после входа в графическую сессию со скрытым
окном, владеет службами и продолжает сбор после закрытия окна. Повторный запуск
ярлыка показывает существующее окно; полный выход останавливает службы.

`CollectionService` выполняет площадки последовательно: Ozon → AliExpress → WB.
Внутри этапа создаются async tasks всех целей, результаты сохраняются по завершении.
Единственный численный предел — `max_in_flight_requests=100` у транспорта каждой
площадки; отдельного card semaphore и плановой частоты стартов нет. Pending цели
текущей площадки обрабатываются до перехода, более ранней — следующим проходом.
Builder удерживает общий ChromeSession на весь run: этапы не перезапускают Chrome,
но открывают/закрывают свои transports и страницы. Профиль и lock ручных проверок
общие. Slot охватывает HTTP до конца тела или подтверждённой остановки I/O;
ожидание очереди исключено из HTTP timeout. Retry/backoff не удерживает slot.
Ozon/Ali используют browser fetch; WB — native SDK и отдельный HTTP bridge,
включая grade/static metadata. Для размеров одного nmId WB разделяет native
ответ, сохраняя точную цену каждого размера; отмена waiter не отменяет соседей.
Сохраняются конечные retries, server Retry-After и coordinated recovery.
Потеря общего Chrome/неподтверждённая остановка I/O прекращают весь run.
Решение: [ADR0015](../adr/0015-shared-request-dispatcher.md).
Сетевой вызов происходит вне транзакции
БД, результаты сохраняются по мере завершения. `ProductNotFound` превращается
в успешное наблюдение `out_of_stock`, а пустой ответ по артикулу Wildberries —
в `not_found`. Ошибки карточек записываются в
запуск с сообщением и traceback, не прерывая остальные карточки. Общая ошибка
запуска переводит его в `failed`. Прямой CLI и worker используют один
`RunExecutor`: токен владельца, heartbeat, создание коннекторов и cleanup.
CLI создаёт owned запуск сразу в running и восстанавливает устаревшие записи
до старта. Worker делает то же до проверки расписания, включая ownerless записи.
Сохранение результата цели, карточки, истории и счётчиков атомарно. Все записи
исполнителя проверяют lease; потеря владения отменяет запросы и закрывает сеансы.
Повтор выбирает существующие supported цели failed/pending/unknown, исключая
succeeded даже без новой точки истории.

Источники: `price_watch/api/routes/runs.py`,
`price_watch/infrastructure/postgres/runs_repository.py`,
`price_watch/worker/worker.py`, `price_watch/application/collection_service.py`,
`price_watch/cli.py`.

## Контракты и границы

- `GET /api/catalog` возвращает cards/groups/deals из одной read-only
  транзакции REPEATABLE READ с общими исходными данными. `PostgresCatalogReader`
  материализует типизированные входы за три SQL-запроса; `CatalogService`
  строит проекции после закрытия транзакции без дополнительных запросов. UI обновляет весь снимок
  вместе и сохраняет прежний снимок при ошибке обновления. Старые GET списков
  cards/groups/deals удалены; мутации и details/history/chart остаются.
  Остальные маршруты: `/api/cards`, `/api/groups`, `/api/runs`, `/api/health`.
  Pydantic преобразует имена полей в `camelCase`; TypeScript-типы и вызовы
  находятся в `frontend/src/types/domain.ts` и `frontend/src/api/client.ts`.
- Коннектор обязан предоставить асинхронные `get_product` и
  `collection_session`. Он возвращает общий `MarketplaceCard`; JSON-схема
  снимка — `marketplace_connector/serialization/product.schema.json`.
  Реальные коннекторы есть для Ozon, AliExpress.ru и Wildberries.
- Ozon-клиент использует системный Chrome с постоянным профилем и Playwright
  по локальному CDP. Он открывает одну общую страницу Ozon на сеанс, запрашивает
  composer JSON через параллельные fetch без навигации на товар, проверяет ответ
  и передаёт его parser/mapper. Цена берётся из
  `cardPrice`; внешний ID нормализуется как строка цифр. В desktop worker
  работает на скрытом дисплее: требующая участия пользователя антибот-проверка
  завершает карточку ошибкой. В видимом CLI подтверждение возможно в терминале.
- AliExpress использует productData с главной страницы и идентичность
  productId:skuId. Одна цена выбранного SKU: coupon → activity → regular.
  Старые карточки без SKU получают ошибку без изменения полей или истории.
  [ADR 0008](../adr/0008-aliexpress-sku-and-shared-browser.md).
- Wildberries отслеживает вариант товара по nmId:optionId; общая страница
  готовит контекст профиля/кошелька и получает detail через runtime витрины.
  Одна цена: WB Кошелёк → обычная при подтверждённой неприменимости.
  [ADR 0009](../adr/0009-wildberries-size-and-wallet-price.md).
- Карточки Яндекс Маркета можно добавить через API/UI,
  но они исключаются из запусков сбора до появления коннектора.

Источники: `price_watch/api/schemas.py`, `price_watch/domain/marketplaces.py`,
`marketplace_connector/application/product_service.py`,
`marketplace_connector/connectors/ozon/async_client.py`,
`marketplace_connector/connectors/ozon/mapper.py`,
`marketplace_connector/browser/session.py`,
`marketplace_connector/connectors/aliexpress/`,
`marketplace_connector/connectors/builder.py`.

Правила выгодности и выбора представителя определены в
`price_watch/domain/catalog_rules.py`; политика шестичасового срока и устаревания —
в `domain/collection_policy.py`. SQL готовит прежние Decimal-агрегаты,
а чистые правила принимают готовые значения. API routes, application и worker
зависят от портов из `price_watch/ports`; `bootstrap.py` создаёт конкретные
адаптеры, clock и политику. Общие ошибки находятся в `domain/errors.py`.

Самостоятельные PostgreSQL-адаптеры собраны композицией. `RunRepository`
реализует порты исполнения, очереди и ручной проверки и владеет целой
транзакцией `save_result`. `HistoryRepository` читает историю и статистику;
общие statement builders находятся в `infrastructure/postgres/queries.py`.
Политика расписания вызывается под прежней advisory lock, поэтому выделение
правила не разделяет конкурентно защищённое чтение и создание запуска.
Внутренний Python-фасад и общий repository Protocol удалены; HTTP/JSON,
схема и данные сохранены. Решение и проверка: [ADR 0007](../adr/0007-application-rules-and-persistence-boundaries.md).

Очередь уведомлений о выгодной цене хранит pending ID, watermark и цены одним
документом localStorage. Ошибка API оставляет работу для повтора с backoff
до 30 секунд независимо от закрытия панели. Обработка фиксируется после
свежего каталога; учитываются актуальные deals с подходящим lastCollectionRunId
и изменённой ценой. Это не доставка всех исторических скидок.

## Подготовленные фото

Список, SKU, плитка и детальная карточка используют `PreparedProductImage` и
защищённый `GET /api/cards/{id}/thumbnail?profile=list|tile|detail&scale=DPR`.
SKU передаёт `variantId`; сервер проверяет принадлежность узким запросом без
истории цен. Порт `ThumbnailReader` принимает URL и физические стороны; реализация
`ThumbnailService` декодирует оригинал и выполняет Lanczos вне event loop.
Три роли, точные размеры и ограничения описаны в [API](../guide/DATA_AND_API.md).

Исходник на диске общий для ролей и одинаковых URL. Производные создаются лениво,
с прозрачными полями, без дополнительного oversampling и без масштабирования
маленькой миниатюры для крупного фото. Независимые LRU сохраняют общий предел
256 МиБ; подробности — [desktop](../guide/NATIVE_DESKTOP.md).
Worker, сборщики, CLI и database-free JSON mode не меняются; исходный `imageUrl`
остаётся в БД/экспорте, миграция и повторный сбор не нужны.

Клиент получает Blob с desktop-авторизацией и освобождает object URL. Query key
включает карточку, SKU, URL, профиль, DPR и ревизию конфигурации API, чтобы поздний
ответ не подменил новое фото. Решение — [ADR0017](../adr/0017-physical-product-images.md),
заменяющее фиксированные 204 px из [ADR0016](../adr/0016-cached-product-thumbnails.md).

## Данные и совместимость

Общий `MarketplaceCard` описывает полученный товар любой площадки без локального
ID и настроек. Ozon-ответ разбирается в `OzonProductData`, затем mapper создаёт
общую модель. `TrackedCard` — проекция настроек товара `marketplace_cards` и
данных выбранного варианта `card_variants`. Название, фото, URL, параметры,
цена и наличие отображаются от главного варианта; группа, теги и участие
в выгодных общие. При сборе `ProductRef` указывает точный вариант, при чтении
карточки её артикул остаётся товарным. Проекции
каталога не требуют чтения полного JSONB-снимка для каждой карточки.

Цены проходят через `Decimal` и `NUMERIC(14,2)` без промежуточного float.
API и CLI передают деньги десятичными строками: цена `"199.90"`, отсутствие —
null; средние и выгода сохраняют точность расчёта. Товарный JSON версии 2.0
заменяет прежний числовой формат цены. Старые JSONB остаются историческими
документами своей версии без переписи, таблицы и ревизии Alembic не менялись.
Решение: [ADR 0005](../adr/0005-marketplace-card-and-tracking-record.md).


SQLAlchemy-модели отделены от доменных объектов. Основные таблицы:
`marketplace_cards` (уникальная пара `marketplace, external_id`),
`product_groups`, `collection_runs`, `collection_run_targets` и `price_history`.
Группа выбирает представителя по минимальной известной цене, независимо от
наличия; при равенстве цен или отсутствии цен — меньший ID. Все её товарные
метрики, в том числе исторический минимум, принадлежат этому представителю;
сбор всё равно идёт по карточкам. Флаг
`deals_enabled` влияет на список выгодных предложений, но не исключает
карточку из сбора.

Наблюдение содержит цену, наличие, время, ID запуска и JSON-снимок. Текущий
сбор добавляет строку только при изменении цены или наличия относительно
последней сохранённой точки. Миграция `0004` оставляла первую и последнюю
точки старого участка одинакового состояния, поэтому ранее записанная история
может содержать обе. `updated_at` карточки может обновиться без новой точки. Удаление
карточки каскадно удаляет её историю; во время активного запуска удаление
запрещено. Импорт документа версии 2 выполняется транзакционно, объединяет
истории по времени и может удалить из локальной истории одинаковые соседние
состояния. Предпросмотр рассчитывает итог без записи. Экспорт содержит карточки,
группы и сохранённые точки истории, но не JSON-снимки и не запуски.

Миграции Alembic идут от `0001_initial` до `0014_run_target_results`. Миграция
`0004` удаляет часть старых наблюдений без возможности восстановить их через
`downgrade`. API применяет
их при старте через синхронное подключение, CLI — по команде `db migrate`.
Ревизия 0014 сохраняет известные цели и данные, обозначает недоказанные
результаты unknown и неполный состав, затем удаляет старый массив целей.
Переход forward-only, смешанные версии не поддерживаются: перед обновлением
остановить старые API/worker/CLI.
Есть механизм принятия старой схемы без таблицы `alembic_version` за `0001`.
Перед запуском миграций на существующих данных нужно изучить их конкретные
ревизии и резервную копию. Подробные маршруты, поля и статистика описаны в
[данных и API](../guide/DATA_AND_API.md).

Источники: `price_watch/infrastructure/postgres/models.py`,
`history_repository.py`, `groups_repository.py`, `transfer_repository.py`,
`migrations.py` в том же каталоге, а также `price_watch/domain/history_merge.py`.

## Проверка изменений

Из корня репозитория: `.venv/bin/python -m unittest discover -s tests -v`,
`npm --prefix frontend run lint` (проверка TypeScript),
`npm --prefix frontend test`, `npm --prefix frontend run test:e2e`,
`npm --prefix frontend run desktop:build`,
`cargo test --locked --manifest-path frontend/src-tauri/Cargo.toml`.
Браузерный E2E запускает тестовый UI с mock API; интеграционный тест PostgreSQL требует отдельной базы
в `TEST_DATABASE_URL`, применяет миграции и меняет её данные. Команды сборки,
браузер и живой Ozon требуют отдельной эксплуатационной проверки.

OpenSpec хранит утверждённое поведение и изменения, когда для них созданы
спецификации. Этот обзор, [ADR](../adr/README.md), backlog, команды запуска
и системные зависимости нужно сверять с кодом при соответствующих изменениях.
