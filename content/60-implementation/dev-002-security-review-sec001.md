---
title: "DEV-002: закрытие трёх находок security review ADR-027 (SEC-001)"
properties:
  - name: Тип контента
    value: [Прочее]
  - name: Фаза
    value: [Pilot]
  - name: Статус
    value: [Draft]
---

# DEV-002: закрытие трёх находок security review ADR-027 (SEC-001)

TDD-закрытие трёх находок security review ADR-027 (координатор ktalk-mcp-599, задача
ktalk-mcp-l1t). Изменены `talk_config.py`, `token_file.py`, `auth.py`; новый модуль
`fs_guard.py`. Три новых тестовых файла (`tests/test_sec001_control_char.py`,
`tests/test_sec001_symlink_guard.py`, `tests/test_sec001_legacy_var_401.py`) —
один файл на находку, красный до починки; `tests/test_diagnostics.py` дополнен/переписан
в части устаревшего сценария 401 (см. находку 3).

## Находка 1 (Major) — control-символ в `write_base_url`

`talk_config.py::write_base_url` экранировал только `\` и `"`; значение с
control-символом (`\n`, `\r`, `\t`, любой `< 0x20`) проходило проверку схемы/netloc
и писалось в TOML буквально, портя документ (следующее чтение падало
`KTalkConfigError`). Починка: явная проверка `any(ord(ch) < 0x20 ...)` ДО парсинга
URL — `ValueError` того же вида, что и у неверной схемы, файл не создаётся. Текст
ошибки не содержит значение (симметрично проверке токена).

Тест: `tests/test_sec001_control_char.py::test_write_base_url_rejects_control_characters_before_write`
(параметризован по `\n \r \t \x00 \x1b`) + отдельный тест-зонд, буквально
воспроизводящий пример из задачи (`https://x\ninjected = "pwn"`).

## Находка 2 (Minor) — симлинк-родитель у `write_base_url`/`write_token`

Оба файла создавали `path.parent` через `mkdir(..., exist_ok=True)` без проверки, не
симлинк ли уже существующий родитель — другой локальный пользователь мог заранее
подложить `~/.config/ktalk-mcp` симлинком на подконтрольный ему каталог. Общий
helper `fs_guard.refuse_symlinked_parent(path)` — новый модуль, не метод в одном из
двух файлов: оба уже импортируют `ktalk_cli.config`, общий helper здесь циклического
импорта не создаёт. Проверяет и сам путь, и непосредственного родителя; каталогов
выше не касается (они могут быть легитимно созданы раньше, например `~/.config`).
Отказ — `ValueError` до `mkdir`/`chmod`, ничего не создаётся и не записывается.

Тесты: `test_write_base_url_refuses_symlinked_parent_directory`,
`test_write_token_refuses_symlinked_parent_directory` — плюс регрессионная пара
на обычный (не-симлинк) путь, чтобы guard не ловил легитимную запись.

## Находка 3 (Minor) — снятая переменная в тексте 401

`auth.py::classify_response` при 401 безусловно упоминал `KTALK_SESSION_TOKEN` —
переменная снята ADR-027 как источник значения, `AuthContext.resolve` уже вёл текст
через `_with_legacy_notice` (называет переменную, только если она реально задана),
а этот путь остался со старым текстом. Починка: тот же `_with_legacy_notice`,
базовый текст — только про `ktalk token set -`.

Побочный эффект: `tests/test_diagnostics.py::test_ac_fr5_2_401_session_mentions_session_token_var`
— тест эпохи ADR-025, писавший безусловный `match="KTALK_SESSION_TOKEN"`, без
собственной очистки `KTALK_*` из окружения. С безусловным текстом он был
зелёным случайно (сообщение всегда содержало переменную); после починки стал
зависим от реального окружения запуска (в котором на машине разработчика была
задана `KTALK_BASE_URL` — сама находка ADR-027 о «частой причине» подтвердилась
на практике). Переписан на пару тестов с явной очисткой legacy-переменных:
«не упоминает, когда не задана» / «называет по имени, не печатая значение,
когда задана» — тот же шаблон, что и остальные тесты `_with_legacy_notice`
(`test_fr42_single_credential_source.py` и др.). Файл не входит в список шести
приёмочных файлов волны ADR-027 — правка легальна.

## Итоговый прогон

```
uv run pytest tests/test_sec001_control_char.py tests/test_sec001_symlink_guard.py \
  tests/test_sec001_legacy_var_401.py tests/test_diagnostics.py \
  tests/test_talk_config.py tests/test_token_file.py tests/test_client.py \
  tests/test_cli_meeting.py tests/test_contour_diagnostics.py tests/test_auth_modes.py \
  tests/test_cli_config_set.py tests/test_settings_config_sources.py \
  tests/test_legacy_config_detection.py tests/test_sync_honest_window.py \
  tests/test_calendar_window_iso8601.py -q
# 148 passed
```

Полный `pytest tests/ -q -n 8` — не гоняется внутри роли (запрет ресурсной
дисциплины, ADR-102 Д3); просьба к координатору о фоновом полном прогоне — в
отчёте задачи.
