---
id: TASK-35
title: Устранить лишнее ожидание при сборе WB и AliExpress
status: Done
assignee: []
created_date: '2026-12-22T07:22:00Z'
updated_date: '2026-12-22T07:59:32Z'
field_updated_at:
  status: '2026-12-22T07:59:32.228Z'
  content: '2026-12-22T07:59:32.228Z'
labels: []
dependencies: []
references:
  - openspec/changes/archive/2026-12-22-fix-collection-waits/spec.md
ordinal: 1340
workflow_history:
  - at: '2026-12-22T07:22:00Z'
    status: To Do
  - at: '2026-12-22T07:22:02Z'
    from: To Do
    status: In Progress
  - at: '2026-12-22T07:57:34Z'
    checked: {ac: [1, 2, 3, 4]}
  - at: '2026-12-22T07:59:32Z'
    from: In Progress
    status: Done
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Определять причину задержек и завершать без повторов операции с подтверждённой окончательной ошибкой.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 В журнале видны длительности этапов и причины повторов
- [x] #2 WB различает состояние витрины и проверку доступа, цена учитывает размер и кошелёк
- [x] #3 AliExpress различает зависание вкладки и медленный запрос
- [x] #4 Повторы учитывают тип ошибки и Retry-After во всех режимах
<!-- AC:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
Прошли 189 проверок. На исходном main воспроизведены три сбоя в тестах снимка каталога, цены Яндекс Маркета и миграции остановки. Цена WB 975 ₽ совпала с витриной. В Chrome три запроса к локальной зависшей вкладке завершились за 6,58 с. Живой AliExpress запросил проверку, повтор пропущен. Причина зависания в №59 неизвестна.
<!-- SECTION:NOTES:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Восстановлен доступ к цене WB. Добавлены проверка отклика AliExpress и замеры времени. Окончательные ошибки сеанса завершаются без повторов.
<!-- SECTION:FINAL_SUMMARY:END -->
