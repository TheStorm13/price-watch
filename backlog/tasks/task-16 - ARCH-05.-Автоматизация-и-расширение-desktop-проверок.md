---
id: TASK-16
title: ARCH-05. Автоматизация и расширение desktop-проверок
status: To Do
assignee: []
created_date: '2026-12-14T08:11:08Z'
labels:
  - архитектура
  - P2
dependencies: []
ordinal: 160
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Изолированный smoke Tauri → API → worker → собственная БД уже существует:
`scripts/smoke_reliability_desktop.py`. Он использует fake connector,
проверяет повтор сбора через настоящий WebView и восстановление API.
Автоматизировать подготовку среды и запуск, определить дополнительные
сценарии и статические проверки: frontend-команда `lint` сейчас выполняет
только TypeScript-проверку. Реальный Ozon и CAPTCHA остаются вне этого smoke.
Не использовать пользовательские данные и не считать mock E2E проверкой
живых служб. Источники: `scripts/smoke_reliability_desktop.py`,
`frontend/package.json`, `docs/guide/TESTING_AND_TROUBLESHOOTING.md`.
<!-- SECTION:DESCRIPTION:END -->
