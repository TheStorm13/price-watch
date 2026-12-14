---
id: TASK-15
title: ARCH-04. Общая фабрика коннекторов
status: To Do
assignee: []
created_date: '2026-12-14T08:11:08Z'
labels:
  - архитектура
  - P3
dependencies: []
ordinal: 150
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
В `price_watch/cli.py` параметры `AsyncOzonClient` отдельно собираются
для прямого сбора и worker. Вынести создание коннекторов в одну фабрику
с явными параметрами браузера, режима и обработчиком проверки. Сохранить
асинхронный контракт, queued-сбор, `main.py collect` и numeric JSON mode
без `DATABASE_URL`. Задача перенесена из прежнего архитектурного backlog.
<!-- SECTION:DESCRIPTION:END -->
