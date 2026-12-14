---
id: TASK-13
title: Таймауты AliExpress в эксперименте с N=8
status: To Do
assignee: []
created_date: '2026-12-14T08:11:07Z'
labels:
  - сбор
  - отложено
dependencies: []
ordinal: 130
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
**Состояние:** отложено пользователем 2026-11-08; причина не установлена.

В двух прогонах на одинаковых 40 SKU с concurrency=8 и без pacing первые
восемь browser fetch evaluations завершились таймаутами без наблюдаемого
HTTP-статуса; остальные 32 запроса не отправились после отказа транспорта.
Весь пул без ограничения в двух других прогонах дал 40/40 успешных результатов.
Перезапуск Chrome и пауза 10 секунд между попытками не устранили сбой N=8.
Это не доказательство блокировки AliExpress или преимущества большего N.

В отдельной будущей задаче установить, где возникал сбой: browser evaluation,
fetch/abort либо координация транспорта. Использовать сохранённые данные;
повторять live-прогон только с конкретной диагностической целью.
Диагностика прежнего N=8 не входит в текущий переход всех коннекторов на
max_in_flight_requests=100; обычные проверки очереди, таймаутов и освобождения
слотов новой реализации остаются обязательными. Запись не означает исправления
или приёмки открытого эксперимента.

Источники: [Ali experiment](../../openspec/changes/experiment-aliexpress-unpaced-concurrency/spec.md),
[первый N=8](../../openspec/changes/experiment-aliexpress-unpaced-concurrency/measurements-n8.json),
[повторный N=8](../../openspec/changes/experiment-aliexpress-unpaced-concurrency/measurements-restart-8.json).
<!-- SECTION:DESCRIPTION:END -->
