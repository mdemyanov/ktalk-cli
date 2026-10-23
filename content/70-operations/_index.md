---
title: Эксплуатация
---

Рунбуки DevOps: установка, миграция, откат. Один файл — одна процедура; решение, из которого
процедура следует, живёт в `content/00-project/adr/`, здесь — только исполняемые шаги
(формат — `OPS-NNN-<slug>.md`, дом заведён [ADR-023](../00-project/adr/ADR-023-open-issues-observability-and-runbook-home.md) §3).

| OPS | Процедура | Статус |
|-----|-----------|--------|
| [OPS-001](OPS-001-registry-migration-rollback.md) | Откат миграции реестра в централизованное хранилище ([ADR-013](../00-project/adr/ADR-013-central-transcript-store.md) §7) | Approved |
| [OPS-002](OPS-002-single-auth-mode-transition.md) | Переход на единственный режим авторизации, снятие персонального API-ключа ([ADR-025](../00-project/adr/ADR-025-single-auth-mode.md)) | Draft |
| [OPS-003](OPS-003-env-var-shadows-token-file.md) | Переменная `KTALK_SESSION_TOKEN` перекрывает файл токена и переживает его ротацию | Approved |
| [OPS-004](OPS-004-pereezd-na-faylovuyu-konfiguratsiyu-i-vypusk-4-0-0.md) | Переезд оператора на файловую конфигурацию (`config.toml`/файл токена) и выпуск 4.0.0 ([ADR-027](../00-project/adr/ADR-027-unified-config-and-honest-sync.md)) | Draft |
| [OPS-005](OPS-005-vypusk-4-0-1-windows-avtorizatsiya.md) | Выпуск 4.0.1 — нативная авторизация на родной Windows, приёмка репортёром и откат ([ADR-028](../00-project/adr/ADR-028-native-windows-authorization-platform-policy.md)) | Draft |
