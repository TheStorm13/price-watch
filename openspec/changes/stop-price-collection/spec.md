# Task: Кнопка «Остановить» на плашке обновления цен

## Goal and acceptance criteria

Пользователь просит останавливать текущий сбор из плашки прогресса. Добавить настоящее
прекращение работы worker, сохраняя уже полученные цены. Решение согласовано пользователем: «Приступай» (2026-11-13).

| Критерий | Проверка |
| --- | --- |
| На плашке queued/running/waiting_for_user доступна кнопка «Остановить» без дополнительного диалога | Component tests и demo E2E |
| После нажатия кнопка показывает «Останавливаем…», повторное нажатие недоступно; ошибка API видима и допускает повтор | Provider/panel tests |
| Worker отменяет выполняющиеся запросы/повторы/ожидание проверки и закрывает ресурсы сбора | Executor и cancellation tests с управляемым fake connector |
| Пока завершается остановка, новый сбор, импорт и удаление участвующих карточек остаются заблокированы | API/repository/frontend tests |
| Плашка после подтверждённой остановки показывает «Обновление остановлено», фактические счётчики, возможность закрыть и повторить оставшиеся цели | Component tests и PostgreSQL retry tests |
| История, уже сохранённые результаты, tracking_enabled и главный вариант сохраняются; после принятия stop результаты больше не записываются | Конкурентный integration test на disposable PostgreSQL |
| Обычный/полный/одиночный/initial/retry запуск останавливается одним путём; расписание и CLI не получают случайных регрессий | Targeted service/worker/API/CLI tests |

## Current system and evidence

Исследовано на HEAD 24aded3, чистое рабочее дерево. CodeGraph и Repowise привязаны
к этому проекту и HEAD. Репозиторий и cross-language wiring проверены в source.

- frontend/src/features/collection/ActiveCollectionPanel.tsx: нет действия остановки;
  терминальные статусы completed/completed_with_errors/failed, закрытие только по завершении.
- CollectionProvider.tsx и api/queries.ts: собирающий статус, восстановление, polling,
  инвалидация каталога и terminal handling перечисляют статусы явно.
- price_watch/api/routes/runs.py и ports/runs.py: есть create/continue/retry, stop отсутствует.
- RunExecutor.execute: параллельные work и heartbeat (5 секунд); при отмене work
  CollectionService отменяет/gather дочерние tasks и выходит из connector sessions.
  Обычная отмена сейчас превращается в failed; не путать её с запросом пользователя.
- runs_repository.py: owner token и row locks защищают запись результатов; _begin_result
  дополнительно содержит SQL-фильтр статусов. touch_run/fail_run/finish_run используют
  проверку владельца; retry берёт только failed/pending/unknown цели.
- models.py: БД ограничивает допустимые статусы check constraint. Поля для stop нет.
- worker/challenge.py: ожидание проверки опрашивает owned status каждые 0.5 секунды.
- collection_policy.py: stale worker обнаруживается по heartbeat, обычно через 30 секунд;
  глобальное расписание считает 6 часов от начала is_full_collection.
- cards_repository.py, transfer_repository.py, ozon_repair.py: активные статусы
  перечислены явно. Предыдущие Alembic migrations не редактировать.
- Native prepare_collection обеспечивает подготовку браузера, stop-команды Tauri нет.
  Не убивать службы/Chrome через UI; ресурсы освобождает выполняющий сбор worker.
- BACKLOG не содержит отдельного согласованного контракта ручной кнопки остановки.

## Agreed solution

### Предлагаемое поведение

Добавить кнопку «Остановить» в footer плашки рядом с областью прогресса, сохранив
читаемые счётчики и перенос в узком окне. После нажатия — «Останавливаем…»;
при stopping состояние восстанавливается и после перезапуска интерфейса. Без диалога
подтверждения. При ошибке сети показать сообщение с возможностью повторить stop;
не скрывать плашку и не изображать отмену завершённой.

Новые состояния запуска: `stopping` (всё ещё активен) и `cancelled` (терминальный,
на экране «Обновление остановлено»). Stopping не открывает Chrome и не предлагает
«Проверка пройдена». Cancelled не считается ошибкой, не показывает 100% вместо
фактического прогресса, не исчезает автоматически; его можно закрыть. Успешные
наблюдения обновляют каталог после terminal transition. Сам факт отмены не является
успешным полным сбором для уведомлений. Старые successful/error правила не менять.

### Контракт и остановка

`POST /api/runs/{id}/stop`, без body, response 200 — актуальный RunResponse.
Отсутствующий id — 404/run_not_found. Повтор stop идемпотентен: stopping/cancelled
возвращает текущее состояние; если завершение успело первым, вернуть уже существующий
terminal status без переписывания результата.

Транзакция блокирует запись запуска. Queued без владельца сразу переводится в cancelled:
worker больше не может его захватить. Running/waiting_for_user переходят в stopping,
сохраняя owner и heartbeat до подтверждения cleanup. Stop и конкурентный claim/finish
должны сериализоваться через ту же запись. С момента фиксации stopping запретить
save_result, discovery и запись ошибок отдельных целей; уже закоммиченные наблюдения
остаются. Транзакция результата, успевшая раньше stop, считается сохранённой.
Незавершённые цели остаются pending и не превращаются в ошибки из-за самой остановки.

Executor различает запрос остановки и настоящую потерю lease: не реализовывать stop
простым удалением owner или generic LeaseLost. Supervisor замечает stopping через
heartbeat/status polling (обычно не позднее одного интервала 5 секунд), отменяет work,
дожидается отмены всех дочерних tasks и выхода из connector/run sessions, затем атомарно
фиксирует cancelled только для того же owner. Проверки в путях записи и challenge
распознают stop раньше очередного heartbeat и приводят к тому же cleanup.
Heartbeat во время cleanup продолжает подтверждать владельца; terminal status не
публикуется до его завершения. Уже отправленный HTTP не может быть «отозван» на стороне
площадки, но его поздний результат не сохраняется.

Ошибку настоящего teardown не скрывать успешной отменой: завершать failed с диагностикой
по существующей модели безопасности браузера. Устаревший stopping после гибели worker
обрабатывается stale recovery как failed/WorkerStopped, не возобновляется автоматически.
Не обещать фиксированное полное время остановки: обнаружение запроса и cleanup различны.
Не добавлять принудительное завершение чужих процессов или новый IPC-сервис.

### Повторы, расписание и consumers

Retry cancelled разрешить существующим endpoint: только прежние failed/pending/unknown
цели, включая неотслеживаемые цели полного запуска; successful цели не повторять,
новые варианты в retry не добавлять. Сохранять правило одного child retry, границы
карточек и discover_all исходного запуска. Если доступных целей нет — прежний 409.

Stopping включить во все актуальные проверки активности: scheduler, карточки/импорт,
repair guards, frontend locks/recovery/polling. Cancelled включить в terminal consumers
и расчёт retryableCount. Восстановление UI не возобновляет cancelled. Оба глобальных
режима по-прежнему учитываются расписанием от начала запуска; отмена не создаёт
немедленный автоматический повтор. Фоновая настройка остаётся включённой.

Обновить RunStatus/RunResponse (где ограничены значения), общий provider, client/mock API,
ActiveCollectionPanel и зависимые тестовые фикстуры. Миграция Alembic расширяет только
check constraint статусов; новые колонки не нужны. История и данные не удаляются.
Существующие строки не меняются. Обновить permanent docs DATA_AND_API.md,
CURRENT_NUANCES.md и specs collection-run-execution/desktop-ui-layout до приёмки.
Архитектура слоёв сохраняется; отдельный ADR не нужен, расширяется существующий lifecycle.

Direct CLI использует общий executor и безопасную отмену, но новых CLI flags не добавлять.
При SIGINT и реальной потере owner сохранить прежнюю диагностику. Numeric/raw без БД
не связан с новым endpoint и продолжает работать. Native build/UI — проверка пользователя.

## Implementation and verification plan

- [x] Исследовать UI, API, executor/lease, cleanup, schema и проверки активности; подготовить решение и критерии.
- [x] Получить согласование этого lifecycle и спеки перед реализацией.
- [x] Через openspec-apply-change добавить миграцию, атомарные stop/finalize, защиту поздних записей, retry cancelled и stopping во все актуальные проверки активности; API tests и disposable PostgreSQL concurrency/migration tests.
- [x] Реализовать обработку stop в executor/heartbeat/challenge с ожиданием cleanup и сохранением worker health; проверить отмену HTTP/retry/waiting, queued/claim/finish races, crash recovery и освобождение worker для следующего запуска.
- [x] Добавить кнопку/состояния/ошибки в panel/provider/client/mock, обновить все frontend consumers статусов; component tests, lint/typecheck, узкий demo E2E.
- [x] Проверить ordinary/full/single/retry, сохранность истории/настроек и CLI/numeric/raw; обновить затронутые постоянные документы, проверить diff, commit и обновить CodeGraph/Repowise.
- [ ] После явной приёмки архивировать change и обновить индексы; unrelated backlog/changes не менять.

## Execution state

Реализация, документация и проверки завершены. Готово к пользовательской приёмке. Согласование: «Приступай» (2026-11-13).
Архивирование ожидает отдельной явной приёмки.

Реализованы API stop, миграция 0024, owned stopping/cancelled, защита поздних записей,
retry cancelled, heartbeat во время cleanup и обработка challenge. StopRequested
наследует BaseException, чтобы штатный запрос остановки не попадал в retry коннекторов
и ошибки отдельных целей; он обрабатывается общим executor. Cleanup сессий и дочерних
запросов защищён от повторной отмены supervisor, настоящий UnsafeBrowserTeardown
не скрывается под cancelled. Frontend сохраняет блокировки до terminal transition,
показывает ошибки stop и оставляет cancelled до ручного закрытия.

Проверено:
- `tests.test_stop_collection`: 10 passed на disposable PostgreSQL 18.6:
  API, queued/claim race, сериализация stop после result, finish-first, поздние writers,
  сохранность истории/предпочтений, retry untracked, cleanup, HTTP/retry/challenge,
  teardown errors, stale stopping, следующий worker run, migration 0023→0024.
- Основной targeted набор Python (stop/service/full refresh/CLI/product retry/application
  rules): 52 passed до добавления одного дополнительного regression test teardown;
  финальный модуль stop повторно проверен целиком (10 passed).
- API/Postgres/reliability/migration regression: 61 passed. Из run_reliability исключён
  ранее доказанный baseline `test_catalog_keeps_one_snapshot_during_collection_write`
  (test double принимает один аргумент вместо двух); его source не менялся.
- Frontend: 160 passed / 38 files; `npm --prefix frontend run lint` (tsc -b) passed.
- Playwright demo: 5 passed, stop queued/running/waiting и оба scope split refresh;
  1280×900 и 390×900. Browser plugin not available; использован проектный Playwright.
  Identity, nonblank, console/page errors, прогресс/блокировки/закрытие и screenshots
  проверены; live marketplace/native UI этим не доказываются.
- Screenshots вне repo: `/tmp/price-watch-stopping-waiting.png`,
  `/tmp/price-watch-stopped-running.png`, остальные `/tmp/price-watch-stop*.png`.
- Numeric/raw без DATABASE_URL и оба CLI imports проверены tests.test_price_watch_cli;
  обычная внешняя cancellation и настоящая LeaseLost — существующими service tests.
- Постоянные документы обновлены: DATA_AND_API, CURRENT_NUANCES,
  collection-run-execution и desktop-ui-layout specs. OpenSpec strict validation passed.
- Repowise change risk рассмотрен: structural warnings о размере/сложности существующих
  panel/provider/repository/executor; новых доказанных функциональных дефектов не установлено.
  Предупреждение BaseException в _session проверено: исключение передаётся в __aexit__
  и повторно выбрасывается; оно не проглатывается, SIGINT/cancellation сохраняются.
  Полный frontend suite и целевые API/DB/executor regression выполнены вместо
  автоматически предложенного полного repo scan. Общий рефакторинг вне задачи не делался.

Native desktop build/UI и live площадки не запускались: desktop проверяет пользователь.
Миграция исполнялась только на отдельной одноразовой БД; пользовательские данные не трогались.

Коммит реализации: `64424bc9118594933beb144d0d4811b5966815c9`.
После коммита CodeGraph: state complete, pending changes 0, worktreeMismatch null.
Repowise index и docs checkpoint проверены на том же SHA, incomplete null,
rescore_pending пуст; обычный update перестроил 119 детерминированных страниц.
Model generation отключена настройкой проекта (docs_enabled false), не включалась.
Тестовый PostgreSQL остановлен. Рабочее дерево перед записью этой проверки чистое.
Следующий шаг: пользовательская проверка остановки в приложении и явная приёмка;
после неё архивирование по vibe-flow. Этот verification commit также требует
обычного обновления индексов/страниц перед передачей результата.
