---
id: TASK-18
title: Сборка приложения для Windows
status: To Do
assignee: []
created_date: '2026-12-14T08:11:08Z'
labels:
- развёртывание
- P3
dependencies: []
ordinal: 180
updated_date: '2026-12-18T07:35:07Z'
priority: low
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Получить воспроизводимую сборку Price Watch под Windows с заранее подготовленным окружением. Установщик, автономная поставка зависимостей, обновления и публикация релиза в объём не входят.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Указать проверенную версию и архитектуру Windows, инструменты сборки и требуемые зависимости запуска.
- [ ] #2 Адаптировать команды frontend и Tauri, отделить мешающие сборке Unix-зависимости в lib.rs и native_services.rs. Сохранить Linux-сборку. Учесть TASK-14.
- [ ] #3 Получить исполняемый файл .exe, описать команду сборки, путь к результату и ограничения запуска. Отдельно указать, что проверено на Windows.
<!-- AC:END -->
