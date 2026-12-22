---
id: TASK-36
title: Показывать «Нет товара» для отсутствующего артикула Wildberries
status: Done
assignee: []
created_date: '2026-12-22T08:20:53Z'
updated_date: '2026-12-22T14:17:54Z'
field_updated_at:
  content: '2026-12-22T14:17:54.126Z'
  status: '2026-12-22T14:17:54.126Z'
labels: []
dependencies: []
references:
  - openspec/changes/archive/2026-12-22-wb-product-missing/spec.md
type: feature
ordinal: 2340
workflow_history:
  - at: '2026-12-22T08:20:53Z'
    status: In Progress
  - at: '2026-12-22T13:01:54Z'
    checked: {ac: [1, 2, 3]}
  - at: '2026-12-22T14:17:54Z'
    from: In Progress
    status: Done
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Wildberries возвращает корректный ответ с пустым списком для артикула 1016029145. Интерфейс сейчас показывает ошибку JSON.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Подтверждённый пустой ответ WB даёт отдельный статус «Нет товара».
- [x] #2 Миграция сохраняет существующие наблюдения и цены.
- [x] #3 Действительный ответ с товаром возвращает обычный статус доступности.
<!-- AC:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Статус «Нет товара» принят. Проверены сбор без повтора, сохранение истории и возврат товара.
<!-- SECTION:FINAL_SUMMARY:END -->
