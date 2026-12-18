---
id: TASK-14
title: Разделение ответственности desktop runtime
status: To Do
assignee: []
created_date: '2026-12-14T08:11:07Z'
labels:
- архитектура
- P2
dependencies: []
ordinal: 140
updated_date: '2026-12-18T07:35:07Z'
priority: medium
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Локальные службы уже выделены в native_services.rs. RuntimeState в lib.rs ещё объединяет управление worker и Chrome, миграцию профиля, окружение и публикацию состояния. Согласовать границы с TASK-25–27 и TASK-18.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Отделить управление службами, браузером, путями и миграцией профиля от обработчиков Tauri. Зафиксировать порядок запуска, восстановления и остановки.
- [ ] #2 Сохранить IPC-команды и вызовы из интерфейса, работу в трее, фоновый сбор, восстановление служб и авторизацию профиля.
<!-- AC:END -->
