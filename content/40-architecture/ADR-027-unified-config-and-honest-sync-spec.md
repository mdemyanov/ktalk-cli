---
title: "ADR-027 spec: единая конфигурация и честный sync — файлы, схема, брифы"
properties:
  - name: Тип контента
    value: [Архитектура]
  - name: Фаза
    value: [Production]
  - name: Статус
    value: [Draft]
---

# ADR-027 spec: единая конфигурация и честный sync — файлы, схема, брифы

**Capability:** `openspec/specs/cli-configuration-mechanism/spec.md`,
`openspec/specs/talk-api-auth-modes/spec.md`,
`openspec/specs/host-project-config-discovery/spec.md`,
`openspec/specs/registry-sync-window/spec.md`,
`openspec/specs/calendar-window-reading/spec.md`

**Опоры:** `src/ktalk_cli/config.py`, `src/ktalk_cli/token_file.py`, `src/ktalk_cli/cli.py`,
`src/ktalk_cli/cli_sync.py`, `src/ktalk_cli/cli_doctor.py`, `src/ktalk_cli/client.py`,
`src/ktalk_cli/registry.py`, `src/ktalk_cli/reconciliation.py`,
`src/ktalk_cli/cli_meetings_read.py`, `README.md`, `pyproject.toml`

Companion-спека к [ADR-027](../00-project/adr/ADR-027-unified-config-and-honest-sync.md).
Источник требований —
[«Единый механизм конфигурации и честный sync»](../30-requirements/unified-config-and-honest-sync.md)
(FR-A…FR-I, NFR-1).

## Таблица «открытый вопрос → решение → где»

| # | Вопрос | Решение | Где |
|---|--------|---------|-----|
| 1 (BA) | Фолбэк нижней границы окна при пустом `last_synced` | 90 дней — решение с запасом, не измерение | ADR-027 п.4, §«Фолбэк первого запуска» ниже |
| 2 (BA) | Схема `config.toml`, версия | `[talk]` / `base_url`, `schema_version = 1` верхнего уровня | ADR-027 п.1, §«Схема `config.toml`» ниже |
| 3 (BA) | Единая точка обнаружения снятых переменных | `config.py::detect_legacy_config()` + `legacy_config_notice()`, четыре вызывающих места | ADR-027 п.3, §«Обнаружение снятых переменных» ниже |
| 4 (BA) | Судьба `--days` в справке | Остаётся явным переопределением; текст `--help`/README переписан без «окна списания» | ADR-027 п.4, §«Точки правки» ниже |
| 5 (координатор) | Запись, родившаяся до `last_synced`, но появившаяся в API позже | Суточный запас: нижняя граница = `last_synced - 1 день`; безопасно из-за идемпотентности `upsert` | ADR-027 п.4, §«Окно и запас» ниже |

## Схема `config.toml`

```toml
schema_version = 1

[talk]
base_url = "https://your-domain.ktalk.ru"
```

Путь: `${XDG_CONFIG_HOME:-~/.config}/ktalk-mcp/config.toml` — та же директория, что
`token_file.py::token_path()` (без `KTALK_TOKEN_FILE`, см. ниже). Права `0644`: значение не
секрет, `0600` файла токена — не прецедент для этого файла. Каталог создаётся `0700` при первой
записи, как и для токена (`token_file.write_token`) — общая директория, общий владелец записи.

`schema_version` читается ДО секций: неизвестная (>1) версия — `KTalkConfigError`, называющий
файл и найденную версию, не тихий игнор незнакомых ключей. Отсутствие ключа в файле,
написанном до этой версии, не встречается — файл новый, ретроактивной миграции с версии 0 нет.
Будущая миграция схемы (не в объёме этой волны) — читает `schema_version`, ветвится на функцию
`_migrate_v{N}_to_v{N+1}`, как только появится второе поле.

Новый модуль `talk_config.py` (аналог `token_file.py` по роли, не по объёму):

```python
def config_path() -> Path:
    """${XDG_CONFIG_HOME:-~/.config}/ktalk-mcp/config.toml — без переменной-переопределения."""

def read_base_url() -> str | None:
    """Значение [talk].base_url или None: файла нет, схема неизвестна — KTalkConfigError,
    остальные причины (пусто, ключ отсутствует) — None, как token_file.read_token()."""

def write_base_url(value: str) -> Path:
    """os.replace поверх временного файла (тот же паттерн, что token_file.write_token),
    права 0644, каталог 0700. Валидация: схема http(s), непустой netloc — иначе ValueError
    с текстом, не значением (симметрично проверке токена)."""
```

## Команда `config` — расширение, не переименование

`cli.py` уже держит `config show` для `.ktalk.toml` (проект-хозяин). Новый файл — другая
сущность (машина оператора, не проект) с тем же словом «конфигурация» в требовании — коллизия
имени, не сущности. Решение: один и тот же CLI-глагол `config`, две независимые области внутри
`show`, новая ветка `set`.

```
p_config = sub.add_parser("config", ...)
config_sub = p_config.add_subparsers(dest="config_command")
p_config_show = config_sub.add_parser("show")
p_config_show.add_argument("--json", action="store_true")
p_config_set = config_sub.add_parser("set")
p_config_set.add_argument("key", choices=["base-url"])   # расширяемо без нового уровня
p_config_set.add_argument("value")
```

`ktalk config set base-url <url>` → `config_command="set", key="base-url", value=<url>`.

`_cmd_config` (расширение существующей функции, не новый файл — 22 строки сегодня, гейт C13
далёк от порога):
- `set`: `talk_config.write_base_url(args.value)`, печатает путь и записанное значение (не
  секрет — можно целиком), подсказку `ktalk auth-status`.
- `show` (текст): печатает новую секцию `## Толк` (`base_url`, путь `config.toml`,
  `token_file.status_payload()` без значения) ПЕРЕД уже существующими секциями `.ktalk.toml`
  (`registry`/`directories`/`routing`/`integrations`) — секции не переименовываются, добавляется
  ведущая.
- `show --json`: верхний уровень получает ключ `"talk"` рядом с уже существующими ключами
  хост-конфига (`registry`, `directories`, `routing`, `integrations`, `path`) — аддитивная
  правка формы, обоснована как часть уже объявленного breaking change 4.0.0 (ADR-027 п.6), не
  вводится отдельно.

## Снятие чтения окружения — `Settings`

```python
class Settings(BaseSettings):
    ktalk_base_url: str | None = None
    ktalk_session_token: str | None = Field(default=None, repr=False)

    model_config = SettingsConfigDict()   # env_file снят целиком

    @classmethod
    def settings_customise_sources(
        cls, settings_cls, init_settings, env_settings, dotenv_settings, file_secret_settings,
    ):
        # ADR-027 п.2: ни окружение, ни .env не читаются ни для одного поля — единственный
        # источник инициализации модели — явные kwargs (в проде их нет, все поля из
        # model_validator ниже).
        return (init_settings,)

    @model_validator(mode="after")
    def _fall_back_to_token_file(self) -> "Settings": ...   # без изменений (уже не читает env)

    @model_validator(mode="after")
    def _fall_back_to_config_file(self) -> "Settings":
        if self.ktalk_base_url:
            return self
        from ktalk_cli.talk_config import read_base_url
        value = read_base_url()
        if value:
            object.__setattr__(self, "ktalk_base_url", value)
        return self

    @property
    def base_url(self) -> str:
        if self.ktalk_base_url:
            return self.ktalk_base_url
        raise KTalkConfigError(_with_legacy_notice(
            "Адрес стенда не задан. Выполните `ktalk config set base-url <url>` (см. README)."
        ))
```

`client.py:79` меняется с `base_url=settings.ktalk_base_url` на `base_url=settings.base_url` —
единственная точка, где `KTalkClient.from_settings` конструируется, и единственная точка
отказа FR-B AC3 (срабатывает до `httpx.AsyncClient(...)`, то есть до сети).

`token_file.py::token_path()` теряет ветку `KTALK_TOKEN_FILE`:
```python
def token_path() -> Path:
    xdg_config_home = os.environ.get("XDG_CONFIG_HOME") or None
    root = Path(xdg_config_home) if xdg_config_home else Path.home() / ".config"
    return root / "ktalk-mcp" / "token"
```

`config.py::resolve_db_path()` теряет блок `env = os.environ.get("KTALK_REGISTRY_DB")` целиком
(строки текущего файла: докстринг тоже правится — он называет `KTALK_REGISTRY_DB` вторым по
приоритету, что после этой правки неверно); порядок остаётся `--db` > `host_config` > машинный
дефолт — приоритет ADR-013 §3 БЕЗ среднего члена.

## Обнаружение снятых переменных

```python
_LEGACY_VARS = (
    "KTALK_SESSION_TOKEN", "KTALK_PERSONAL_API_KEY",
    "KTALK_REGISTRY_DB", "KTALK_BASE_URL", "KTALK_TOKEN_FILE",
)

def detect_legacy_config() -> list[dict]:
    """[{"name": ..., "source": "окружение"|".env в рабочем каталоге"}] — значения переменных
    в возврат не попадают ни в каком виде."""
    found = [{"name": n, "source": "окружение"} for n in _LEGACY_VARS if n in os.environ]
    seen = {f["name"] for f in found}
    dotenv = Path(".env")
    if dotenv.is_file():
        try:
            for line in dotenv.read_text(encoding="utf-8", errors="ignore").splitlines():
                key = line.strip().split("=", 1)[0].strip()
                if key in _LEGACY_VARS and key not in seen:
                    found.append({"name": key, "source": ".env в рабочем каталоге"})
                    seen.add(key)
        except OSError:
            pass
    return found

def legacy_config_notice(found: list[dict] | None = None) -> str | None:
    found = detect_legacy_config() if found is None else found
    if not found:
        return None
    names = ", ".join(f"{f['name']} ({f['source']})" for f in found)
    return (
        f"Обнаружены снятые переменные конфигурации: {names} — заданы, но больше не читаются "
        "(частая причина — блок `env` в ~/.claude/settings.json). Уберите их; работа "
        "продолжается на файле токена/config.toml."
    )

def _with_legacy_notice(message: str) -> str:
    notice = legacy_config_notice()
    return message if notice is None else f"{message}\n{notice}"
```

Четыре вызывающих места:
1. `cli.py::main()`, до диспетчеризации — замена `warn_if_legacy_key_present()`
   (одна переменная → все пять), тот же принцип «однократно за процесс», проходит через
   `redact_secrets`.
2. `cmd_auth_status` (`cli_sync.py`) — `data["legacy_env"] = detect_legacy_config()`; текстовый
   режим печатает `legacy_config_notice()`, если не `None`.
3. `cmd_doctor` (`cli_doctor.py`) — новый пункт `_legacy_env_item()`, всегда
   `failed=False` (FR-D: обнаружение не блокирует), результат добавляется в payload под ключом
   `legacy_env`, не в список `failed_items`.
4. `Settings.base_url`/`Settings.auth_credential` — оба свойства оборачивают текст отказа через
   `_with_legacy_notice` перед `raise KTalkConfigError(...)`.

`redact_secrets` расширяется с одной переменной (`_LEGACY_PERSONAL_API_KEY_VAR`) до цикла по
`_LEGACY_VARS`, тем же паттерном (`os.environ.get(name)`, замена на `***REDACTED***`, значение
никогда не сохраняется отдельно от текста, который оно чистит).

## `doctor` — правка `_workspace_item`

```python
def _workspace_item() -> tuple[dict, bool]:
    settings = Settings()
    try:
        base_url = settings.base_url
    except KTalkConfigError:
        return {"base_url": None, "source": "не задан"}, True
    source = "config.toml" if settings.ktalk_base_url == base_url else "config.toml"
    return {"base_url": base_url, "source": source}, False
```
Ключ `"workspace"` добавляется в список `failed` при провале — раньше отсутствие адреса не
могло провалить `doctor`, потому что плейсхолдер-домен всегда присутствовал (сам этот факт и
есть снимаемый дефект).

## Окно и запас (FR-G + вопрос координатора)

```python
_FIRST_SYNC_FALLBACK_DAYS = 90   # решение, не замер — ADR-027 п.4
_SYNC_OVERLAP_DAYS = 1           # запас на задержку появления записи в выдаче API

def _window_start(days: int | None, last_synced: str | None) -> str:
    if days is not None:
        return (date.today() - timedelta(days=days)).isoformat()
    if last_synced:
        return (date.fromisoformat(last_synced) - timedelta(days=_SYNC_OVERLAP_DAYS)).isoformat()
    return (date.today() - timedelta(days=_FIRST_SYNC_FALLBACK_DAYS)).isoformat()
```
`cmd_sync` читает `reg.get_meta("last_synced")` ДО вызова `_fetch_recordings` (сегодня момент
чтения не определён — метод пишется только ПОСЛЕ успешного sync, значит для текущего прогона
значение всегда предыдущего, более раннего запуска — гонки внутри одного процесса нет). Явный
`--days N` передаётся первым параметром и полностью перекрывает оба остальных случая (FR-G
AC2, регрессия не создаётся). Оверлап безопасен: `upsert_recording` (`registry.py:406-431`)
матчит по `recording_id`, при повторном приходе уже известного id выполняет `UPDATE`
не-статусных полей, не второй `INSERT` — задваивания записей от суточного нахлёста не будет
(тот же вывод справедлив и для фолбэка 90 дней после `migrate`, где реестр уже может быть
непуст).

## Точки правки (полный список)

| Файл | Правка |
|------|--------|
| `config.py` | `Settings.settings_customise_sources`, `ktalk_base_url: str \| None`, `_fall_back_to_config_file`, свойство `base_url`, `resolve_db_path` без `KTALK_REGISTRY_DB`, `detect_legacy_config`, `legacy_config_notice`, `_with_legacy_notice`, `redact_secrets` на пять переменных; `warn_if_legacy_key_present` удаляется (заменена вызовами `legacy_config_notice` в местах-потребителях) |
| `talk_config.py` (новый) | `config_path`, `read_base_url`, `write_base_url` |
| `token_file.py` | `token_path` без `KTALK_TOKEN_FILE` |
| `client.py` | строка 79: `settings.ktalk_base_url` → `settings.base_url` |
| `cli.py` | `p_config`: подпарсер `set`; `_cmd_config`: ветка `set`, секция `talk` в `show` |
| `cli_sync.py` | `cmd_sync`: снят вызов `reg.expire_new`, снят ключ `expired` из `--json`, `_window_start` читает `last_synced` до вызова `_fetch_recordings`; `cmd_auth_status`: поле `legacy_env` |
| `cli_doctor.py` | `_workspace_item` — правило отказа; новый `_legacy_env_item`, включение в payload |
| `registry.py` | удаление метода `expire_new` (строки 546-562 текущего файла) |
| `reconciliation.py` | `dry_run_report`: `mismatch = bool(comparison["only_in_existing"])` |
| `cli_meetings_read.py` | `date.fromisoformat(args.start/.end)` → `datetime.fromisoformat(...).date()` |
| `README.md` | раздел «Конфигурация»/«Авторизация»: файл токена, `config.toml`, отсутствие переменных/`.env`, снятие `expired`; строка команды `sync` — без «окна списания» |
| `pyproject.toml` | версия `3.0.2` → `4.0.0` |

## Граница

- Не описывает формат будущей второй версии схемы `config.toml` — только резервирует поле
  `schema_version` и точку ветвления.
- Не восстанавливает команду массового списания (`mark-skipped --older-than`) — решение
  владельца из требования, вне рамок.
- Не переносит `--days` в `.ktalk.toml`/`config.toml` — остаётся флагом CLI, как сегодня.
- Не пишет и не публикует OPS-004 — рунбук релиза 4.0.0 заводит DevOps по брифу ниже.

## Контракт с QA-author

**Acceptance scenarios (полный список из пяти capability-спек, изменённые/добавленные этим
требованием):**
- `ktalk config set base-url` persists the value `config show`/every command read
- `KTALK_BASE_URL` has no effect
- No base URL configured yet fails with the exact command to run
- A `.env` file with `KTALK_*` keys in the working directory is not read
- `XDG_CONFIG_HOME` is still honored as a platform convention, not a package variable
- `auth-status`/`doctor` names a superseded variable it finds set (два сценария)
- A configuration-error message names a superseded variable it finds set
- A working ritual succeeds despite a superseded variable being set
- The superseded variable's value never appears in any diagnostic text
- Discovering a missing value never writes a file
- `KTALK_REGISTRY_DB` has no effect on the resolved path (`host-project-config-discovery`)
- A `new` record older than the sync window keeps its status
- `sync --json` carries no `expired` key
- An existing record's non-status fields are still refreshed
- A gap longer than the old fixed default does not lose records
- An explicit `--days N` still overrides the default lower bound
- New-only identifiers do not block a real sync
- Identifiers missing from the fetched window still block a real sync
- A date-time with an explicit time component / `Z`-suffix / UTC offset is accepted
  (`calendar-window-reading`)

**Архитектурный контекст:** компоненты — `Settings`/`talk_config.py` (конфигурация),
`token_file.py` (credential), `host_config.py` (проектный конфиг, не путать), `cli_sync.py` +
`registry.py` (окно и upsert), `reconciliation.py` (сверка id), `cli_meetings_read.py` +
`calendar_reader.py` (парсинг границ). Интеграции — нет внешних, только локальная файловая
система (`config.toml`, файл токена, `.env` только на чтение имён ключей) и SQLite реестр.
Границы доверия — CLI-аргументы и файлы, которые пишет сам процесс, не сеть.

**Edge cases / граничные условия:**
- `config.toml` со `schema_version` больше поддерживаемой — отказ, не тихий игнор новых полей.
- `.env` с синтаксически некорректной строкой (без `=`) — не должна ронять детектор снятых
  переменных, только не даёт ложного совпадения.
- Суточный оверлап окна ровно на границе полуночи между локальным временем и датой сервера —
  сравнение идёт по календарной дате (`date`), не по времени; расхождение часовых поясов не
  тема этого требования (сервер уже фильтрует по датам, ADR текущего sync не расширяет модель
  времени).
- Одновременная запись `config.toml`/файла токена двумя процессами — тот же `os.replace`-паттерн,
  что и у токена, атомарность уже проверена тестами `token_file.py`.
- `KTALK_REGISTRY_DB` задана ОДНОВРЕМЕННО с `.ktalk.toml`, задающим `registry.db_path`, — путь
  реестра резолвится по `.ktalk.toml`, обнаружение снятой переменной всё равно срабатывает.

**Рекомендация по пирамиде тестов:**

| Группа AC | Уровень | Обоснование |
|-----------|---------|-------------|
| `config.toml`/`.env`/`KTALK_*` не читаются, `settings_customise_sources` | unit | чистая проверка модели `Settings`, без сети и файловой системы кроме временных путей |
| Обнаружение снятых переменных (`detect_legacy_config`, редактирование в `auth-status`/`doctor`/отказах) | unit | детерминированная функция от `os.environ`/временного `.env` |
| `config set base-url` / `config show` (запись+чтение файла, права, JSON-форма) | integration | реальная файловая система (временный `XDG_CONFIG_HOME`), не только модель |
| `sync` — окно, оверлап, `expire_new` отсутствует, `expired` снят | integration | реальный `Registry` (SQLite), фиктивный API-клиент |
| `--dry-run` — новое условие блокировки | unit | чистая функция `dry_run_report` над списками id |
| `list-calendar` — парсинг границ | unit | `cli_meetings_read.py`-парсер изолированно от сети |
| Полный путь `ktalk sync` от CLI-аргументов до записи в реестр | e2e | по прецеденту существующих e2e sync-тестов пакета |

## Бриф для Dev

**Архитектура:** этот файл. **Требование:**
[unified-config-and-honest-sync.md](../30-requirements/unified-config-and-honest-sync.md).
**Фаза:** 4.0.0.

**Реализовать:** таблицу «Точки правки» выше, в порядке: `talk_config.py` (новый модуль, без
зависимостей от остального) → `token_file.py`/`config.py` (снятие env-веток,
`settings_customise_sources`, `detect_legacy_config`) → `client.py` (переключение на
`.base_url`) → `cli.py` (команда `config set`) → `cli_sync.py`/`registry.py` (окно, оверлап,
удаление `expire_new`, снятие `expired`) → `cli_doctor.py` (`_workspace_item`,
`_legacy_env_item`) → `reconciliation.py` (условие `mismatch`) → `cli_meetings_read.py`
(парсинг ISO) → `README.md`/`pyproject.toml` (версия, тексты).

**Порядок:** фикстуры (временный `XDG_CONFIG_HOME`, фиктивный `.env`) → интерфейсы
(`talk_config.py` API) → реализация → тесты, как в общем правиле нютаты.

**Acceptance scenarios:** список в «Контракте с QA-author» выше — по имени.

## Бриф для DevOps

**Архитектура:** этот файл. **Рунбук:** `content/70-operations/OPS-004-<slug>.md` (номер 4
выдан `.nauta-ids.yaml`, эпик ktalk-mcp-599).

**Подготовить:**
- Рунбук перехода оператора: как перенести значения из `env`-блока
  `~/.claude/settings.json`/`.env` в `ktalk token set`/`ktalk config set base-url` до обновления
  до 4.0.0 (по прецеденту OPS-002 — переход при снятии `KTALK_PERSONAL_API_KEY`).
- Явный список того, что перестаёт читаться: пять переменных, `.env` в cwd — со ссылкой на
  `auth-status`/`doctor` как самопроверку после перехода.
- Откат: если `config.toml`/файл токена не заведены и переход не завершён, все команды честно
  отказывают с точной командой восстановления (FR-E) — рунбук называет это ожидаемым поведением,
  не аварией.

**NFR из BA:** NFR-1 (версия 4.0.0 явно в `pyproject.toml` и README, снятие `expired`-ключа
названо явно потребителям `sync --json`, в первую очередь навыку `ktalk-registry` плагина
`ktalk`, issue naon#14 — сама миграция ритуала вне этого репозитория).
