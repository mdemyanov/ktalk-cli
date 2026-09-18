---
title: "ADR-027: Единый механизм конфигурации и честный sync"
properties:
  - name: Тип контента
    value: [ADR]
  - name: Фаза
    value: [Production]
  - name: Статус
    value: [Draft]
---

# ADR-027: Единый механизм конфигурации и честный sync

**Дата:** 2026-09-18

**Capability:** `openspec/specs/cli-configuration-mechanism/spec.md`,
`openspec/specs/talk-api-auth-modes/spec.md`,
`openspec/specs/host-project-config-discovery/spec.md`,
`openspec/specs/registry-sync-window/spec.md`,
`openspec/specs/calendar-window-reading/spec.md`

**Опоры:** `src/ktalk_cli/config.py`, `src/ktalk_cli/token_file.py`,
`src/ktalk_cli/cli_sync.py`, `src/ktalk_cli/registry.py`, `src/ktalk_cli/cli_doctor.py`,
`src/ktalk_cli/client.py`, `src/ktalk_cli/reconciliation.py`, `src/ktalk_cli/cli_meetings_read.py`,
`src/ktalk_cli/cli.py`, `content/00-project/adr/ADR-025-single-auth-mode.md`,
`content/00-project/adr/ADR-013-central-transcript-store.md`

## Контекст

[«Единый механизм конфигурации и честный sync»](../../30-requirements/unified-config-and-honest-sync.md)
(FR-A…FR-I, issue tools-ai/ktalk-plugin#13) снимает три пересекающихся источника
конфигурации (`KTALK_*`, `.env` в cwd, файлы команд) до одного механизма на значение, и чинит
два дефекта `sync` плюс один — `list-calendar`. Решение частично отменяет: **ADR-025**
(`redact_secrets`/предупреждение о снятой переменной были спроектированы под одну переменную,
`KTALK_PERSONAL_API_KEY` — обобщаются на пять) и **ADR-013 §3** (приоритет пути реестра терял
средний член `KTALK_REGISTRY_DB`). Ни статус, ни тело этих ADR не меняются — только их
Consequences получают строку supersede.

## Решение

**1. `config.toml` — новый файл, новая команда, без коллизии с `.ktalk.toml`.**
`${XDG_CONFIG_HOME:-~/.config}/ktalk-mcp/config.toml` (рядом с файлом токена), права `0644`
(содержимое не секрет — только адрес стенда), TOML-секция `[talk]`, ключ `base_url`,
целочисленный `schema_version = 1` на верхнем уровне для будущих миграций. `.ktalk.toml`
(конфиг проекта-хозяина, `host_config.py`) — другая сущность на другом уровне (проект, не
машина оператора); имя команды `config` в `cli.py` уже занято под неё. Существующая подкоманда
`config show` расширяется, не переименовывается: печатает секцию `talk` (адрес, путь
`config.toml`, присутствие/пригодность файла токена — без значения) поверх уже печатаемых
секций `.ktalk.toml`. Новая подкоманда `config set base-url <url>` пишет `config.toml` тем же
`os.replace`-паттерном, что `token_file.write_token`. Детали схемы, argparse и текстов —
companion-спека.

**2. `Settings` перестаёт читать окружение и `.env` целиком.** `pydantic-settings` не имеет
флага «выключить источник» — источники исключаются переопределением classmethod
`settings_customise_sources`, возвращающим только `(init_settings,)`: `env_settings` и
`dotenv_settings` в возврат не попадают, значит ни `KTALK_*`, ни `.env` физически не читаются
моделью. `env_file=".env"` из `model_config` снимается тем же коммитом — иначе он декларирует
источник, которого фактически нет, и вводит в заблуждение читателя кода. `ktalk_base_url`
теряет плейсхолдерный дефолт `"https://your-domain.ktalk.ru"` (дефолт-фальшдомен и есть
дефект FR-B: команда работала на нём молча вместо честного отказа) — становится `None`,
заполняется `model_validator` из `config.toml` тем же приёмом, что и токен из файла; свойство
`Settings.base_url` кидает `KTalkConfigError` с точной командой `ktalk config set base-url
<url>` при пустом значении. `client.py:79` переключается на `settings.base_url` (не сырое
поле) — отказ срабатывает до конструирования `httpx.AsyncClient`, то есть до сети (FR-B AC3).
`token_file.py::token_path` и `config.py::resolve_db_path` теряют шаги
`KTALK_TOKEN_FILE`/`KTALK_REGISTRY_DB` — единственный оставшийся источник обоих путей,
`XDG_CONFIG_HOME`, не трогается.

**3. Одна функция обнаружения, не пять веток.** `config.py::detect_legacy_config()` проверяет
пять имён (`KTALK_SESSION_TOKEN`, `KTALK_PERSONAL_API_KEY`, `KTALK_REGISTRY_DB`,
`KTALK_BASE_URL`, `KTALK_TOKEN_FILE`) в `os.environ` и построчно — только по имени ключа,
до `=`, значение не читается — в `.env` рабочего каталога, если он существует.
`legacy_config_notice()` строит текст на её результате. Единая точка вызывается из четырёх
мест: `cli.py::main()` (однократно за процесс — обобщение точки ADR-025 §2 с одной переменной
на пять), `cmd_auth_status`/`cmd_doctor` (поле `legacy_env` в теле ответа) и обеих точек
отказа конфигурации (`Settings.base_url`, `Settings.auth_credential`) — сообщение об
отсутствующем значении дополняется, не заменяется. `redact_secrets` расширяется с одной
переменной до всех пяти по тому же принципу (значение читается из `os.environ` только ради
маскирования, никогда не сохраняется). Полный контракт и код — companion-спека.

**4. `sync`: `expire_new` удаляется, ключ `expired` снят, окно — от `last_synced` с суточным
запасом.** `cmd_sync` перестаёт вызывать `reg.expire_new`; метод `Registry.expire_new`
удаляется из `registry.py` — вызывающих мест не остаётся, содержать мёртвый метод
противоречит уже принятой в этом дереве практике (ADR-025 §4, `get_participants_report`).
Нижняя граница окна по умолчанию — `meta.last_synced` минус **1 день** запаса: запись,
рождённая накануне `last_synced`, но появившаяся в выдаче API с задержкой обработки, не
теряется, а повторная выборка уже известного `recording_id` не создаёт дубликата —
`upsert_recording` определяет строку по первичному ключу (`registry.py:406-431`), и правит
только не-статусные поля существующей записи. Явный `--days N` не изменяет этот путь (FR-G
AC2, регрессия). Фолбэк первого запуска (`last_synced` пуст) — **90 дней**: число не измерено
(BA не называет его, событий сопоставимого масштаба в требовании нет) и не выдаётся за замер —
это решение с запасом на случай регистра, ещё не видевшего ни одной успешной `sync`; цена
завышения — лишние страницы пагинации, не потеря данных (та же идемпотентность upsert), цена
занижения при прежнем `--days 7` — ровно дефект, который открыл это требование. Текст `--days`
в `--help` (сейчас его нет вовсе) и строка README (`sync [--days 7] ...`, «экспирировать `new`
старше N дней → `skipped`») переписываются: `--days N` — явное переопределение нижней границы,
не окно списания, которого больше нет.

**5. `--dry-run` блокирует только на потере id, `list-calendar` принимает время.**
`reconciliation.py::dry_run_report` меняет условие `mismatch` с
`only_in_fetched or only_in_existing` на `bool(only_in_existing)` — новые записи, отсутствующие
в реестре, перестают выглядеть как расхождение (FR-H). `cli_meetings_read.py` заменяет
`date.fromisoformat(args.start)` на `datetime.fromisoformat(args.start).date()` — стандартная
библиотека Python 3.12 (`requires-python = ">=3.12"`, `pyproject.toml`) принимает суффикс `Z`
и явное смещение начиная с 3.11, отдельный парсер не нужен (FR-I).

**6. Breaking change, версия 4.0.0.** Пять снятых `KTALK_*`-переменных и `.env` как источник —
публичный интерфейс пакета того же класса, что снятие `KTALK_PERSONAL_API_KEY` в 3.0.0
(ADR-025 §5); `sync --json` теряет ключ `expired`, который читает потребитель вне этого
репозитория (навык `ktalk-registry` плагина `ktalk`, issue naon#14 — вне рамок правки здесь).
Версия — **4.0.0**, `pyproject.toml` (сейчас `3.0.2`) и README («Конфигурация»/«Авторизация»)
называют это явно (NFR-1). Рунбук перехода оператора — **OPS-004** (номер выдан
`.nauta-ids.yaml`, файл заводит DevOps) — бриф ниже.

## Последствия

**Positive:** конфигурация каждого значения — один читаемый источник вместо трёх конкурирующих;
обнаружение снятой переменной централизовано в одной функции, а не пяти независимо
написанных веток; `sync` больше не портит статус существующей записи как побочный эффект чтения.

**Negative:** `config.toml` — четвёртый файл конфигурации рядом с `.ktalk.toml` и файлом
токена, разница по смыслу (машина vs проект vs секрет) не самоочевидна без документации;
фолбэк 90 дней и запас 1 день — решения без измерения, ошибка калибровки обнаружится только
живой эксплуатацией.

**Mitigations:** README и `doctor`/`config show` называют все три файла явно, с путём каждого;
90 дней и 1 день зафиксированы как решения SA с явным обоснованием (не замер) — пересмотр
через тот же процесс, что и любой другой калиброванный порог этого дерева.

## Альтернативы

- **Хранить адрес стенда в `.ktalk.toml`.** Отклонено: адрес — машинная настройка оператора
  (тот же секрет-класс, что токен), а `.ktalk.toml` — конфигурация проекта-хозяина, которую
  типично коммитят в репозиторий проекта; смешение унесло бы адрес стенда в git.
- **Оставить `KTALK_BASE_URL` как один из источников `config.toml` (второй приоритет).**
  Отклонено буквальным текстом FR-B: «не читается ни на одном шаге» — не просто «не
  единственный источник».
- **Держать `expire_new` неиспользуемым, на случай возврата команды списания.** Отклонено:
  «Вне рамок» требования явно называет судьбу `mark-skipped --older-than` нерешённой отдельно
  от этой волны — держать код под гипотетическое решение владельца противоречит YAGNI и
  прецеденту ADR-025 §4.

## Related articles

- [Единый механизм конфигурации и честный sync](../../30-requirements/unified-config-and-honest-sync.md) — источник FR-A…FR-I, NFR-1.
- [ADR-025](ADR-025-single-auth-mode.md) — предупреждение об одной снятой переменной и
  `redact_secrets` обобщаются здесь на пять; статус и текст ADR-025 не меняются.
- [ADR-013](ADR-013-central-transcript-store.md) §3 — приоритет пути реестра теряет
  `KTALK_REGISTRY_DB` как средний член; статус и текст ADR-013 не меняются.
- [ADR-003](ADR-003-auth-modes.md) — исходное появление `KTALK_PERSONAL_API_KEY`, снятой
  переменной этого решения наряду с четырьмя остальными.
- Companion-спека: [ADR-027-unified-config-and-honest-sync-spec.md](../../40-architecture/ADR-027-unified-config-and-honest-sync-spec.md).
