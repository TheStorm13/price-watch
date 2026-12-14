---
id: TASK-14
title: ARCH-01. Разделение ответственности desktop runtime
status: To Do
assignee: []
created_date: '2026-12-14T08:11:07Z'
labels:
  - архитектура
  - P2
dependencies: []
ordinal: 140
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Локальные службы уже вынесены в `native_services.rs`, но `RuntimeState`
в `lib.rs` по-прежнему объединяет управление worker и Chrome, миграцию
профиля, окружение и публикацию состояния. Определить границы компонентов
и явный порядок запуска и остановки. Сохранить IPC, фоновый режим,
восстановление служб и жизненный цикл профиля. Эта задача объединяет
прежний пункт «Упорядочение запуска desktop-служб».
<!-- SECTION:DESCRIPTION:END -->
