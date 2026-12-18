---
id: TASK-31
title: Пакетная проверка SKU и чтение карточек в CLI
status: To Do
assignee: []
created_date: '2026-12-18T07:34:57Z'
labels:
- postgresql
- P2
dependencies: []
ordinal: 310
priority: medium
updated_date: '2026-12-18T07:35:07Z'
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Устранить запросы по одному объекту в transfer_repository.py и card list. Показать изменение числа запросов на синтетических данных.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Получать владельцев SKU Ozon и Яндекс Маркета пакетами. Сохранить порядок блокировок, диагностику конфликтов и атомарность импорта.
- [ ] #2 Возвращать primary_external_id в исходной выборке списка карточек. Сохранить вывод CLI без отдельного чтения вариантов каждой карточки.
<!-- AC:END -->
