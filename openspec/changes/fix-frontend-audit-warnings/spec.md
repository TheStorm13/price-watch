# Task: Устранить npm audit warnings во frontend

## Goal and acceptance criteria

Убрать 3 предупреждения npm audit (2 moderate, 1 high) исправлением зависимостей.
Пользователь после разбора причин явно попросил «Исправь эти предупржедения».
Успех: полный npm audit показывает 0 vulnerabilities, frontend tests и tsc проходят,
изменения зависимостей точечные и воспроизводимы через lockfile. Сообщение funding
информационное; не скрывать аудит или funding настройками npm.

## Current system and evidence

HEAD перед изменением: 091a901. Рабочее дерево чистое. frontend/package.json фиксирует
vitest 5.0.1 и jsdom 30.1.0. npm audit подтверждает @vitest/mocker/vitest moderate
(исправлено начиная с 5.0.3) и undici high (<8.12.2). npm explain undici показывает
цепочку jsdom → undici ^8.10.2: обе ветки относятся к devDependencies.
Production-only audit имеет 0 vulnerabilities. Node v26.13.1 удовлетворяет требованиям
undici >=22.19.0. frontend/vite.config.ts использует vitest/config и jsdom для всех
src/**/*.test.{ts,tsx}; значит обновление проверяется всем frontend unit-набором.
Repowise привязан к этому HEAD; package manifests имеют лишь исторический сигнал.

## Agreed solution

В рамках прямого запроса на исправление уже исследованных предупреждений обновить
Vitest до исправленного patch 5.0.3 с сохранением exact pin. Его mocker обновится
согласованно. Обновить только транзитивный undici в допустимом диапазоне jsdom через
npm update undici; не добавлять direct dependency/override. Зафиксировать полученные
версии в frontend/package-lock.json и проверить diff, чтобы не обновлять остальные
пакеты без причины. Не использовать audit fix --force, не менять API/UI/сбор данных,
не трогать Rust/Python зависимости. Изменений постоянных продуктовых контрактов нет;
достаточно manifest, lockfile и этой спеки. Funding не является неисправностью.
Нативную сборку и native smoke не запускать: они принадлежат пользователю.
Приёмка результата остаётся отдельной пользовательской стадией vibe-flow.

## Implementation and verification plan

- [x] Подтвердить audit, цепочки зависимостей, исправленные версии и допустимый диапазон; записать точечное решение в рамках запроса пользователя.
- [x] Обновить exact Vitest до 5.0.3 и транзитивный undici; проверить только ожидаемые изменения manifest/lockfile и отсутствие vulnerabilities.
- [x] Выполнить весь frontend unit-набор и TypeScript; проверить установку из lockfile без изменения версий.
- [x] Проверить diff, commit и обновить CodeGraph/Repowise; предъявить результат на приёмку.
- [ ] После явной приёмки архивировать change по vibe-flow и обновить индексы.

## Execution state

Установлены Vitest/@vitest/mocker/@vitest/spy 5.0.3 и undici 8.12.4. Связанные
транзитивные изменения Vitest: why-is-node-running 3.2.1 (вместо 2.3.0, удалены
siginfo/stackback), magic-string 1.4.5, @types/estree 1.0.10. Production pins не менялись.

Выполнено:
- npm install --save-dev --save-exact vitest@5.0.3 и npm update undici — успешно.
- npm ci — чистая установка из lockfile успешна, 253 packages installed, 0 vulnerabilities.
- npm --prefix frontend audit --json — 0 info/low/moderate/high/critical.
- npm --prefix frontend test — 38 файлов, 154 теста прошли на Vitest 5.0.3.
- npm --prefix frontend run lint — tsc успешен.
- openspec validate fix-frontend-audit-warnings --strict и git diff --check — успешны.
- Diff lockfile прочитан; Repowise review: только конфигурация/документация, анализ
  кода здесь неприменим. Весь рекомендованный frontend unit-набор выполнен.

Funding остаётся информационным сообщением. Новый Vitest выводит статистику стоимости
создания jsdom; это рекомендация оптимизации тестов, изоляция тестов не менялась.
Нативная сборка, native UI и live-сбор не запускались; runtime-код не изменён.
Реализация закоммичена в e84043e. CodeGraph обновлён (pendingChanges=0,
worktreeMismatch=null); Repowise index/docs checkpoints соответствуют e84043e,
incomplete=null, rescore_pending=[]. Следующий шаг — пользовательская приёмка. Приёмка ещё не получена; другие активные changes не менялись.
