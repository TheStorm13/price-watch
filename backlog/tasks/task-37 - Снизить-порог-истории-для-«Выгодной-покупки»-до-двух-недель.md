---
id: TASK-37
title: Снизить порог истории для «Выгодной покупки» до двух недель
status: Done
assignee: []
created_date: '2026-12-22T14:18:34Z'
updated_date: '2026-12-22T19:45:37Z'
field_updated_at:
  content: '2026-12-22T19:45:37.581Z'
  status: '2026-12-22T19:45:37.581Z'
labels: []
dependencies: []
references:
  - openspec/changes/archive/2026-12-22-purchase-history-two-weeks/spec.md
type: enhancement
ordinal: 2340
workflow_history:
  - at: '2026-12-22T14:18:34Z'
    status: In Progress
  - at: '2026-12-22T19:41:29Z'
    checked: {ac: [1, 2]}
  - at: '2026-12-22T19:45:37Z'
    from: In Progress
    status: Done
---

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Условия по диапазону и доле выгоды доступны при истории строго больше 14 суток.
- [x] #2 Граница в 14 суток проверена в Python и демо. Целевая цена доступна сразу.
<!-- AC:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Порог снижен до 14 суток в каталоге и демо. Граница и независимость целевой цены покрыты тестами.
<!-- SECTION:FINAL_SUMMARY:END -->
