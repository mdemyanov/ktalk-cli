import os
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

if TYPE_CHECKING:
    from ktalk_cli.host_config import HostConfig

# ADR-027 (обобщение ADR-025 с одной переменной на пять): снятые переменные
# конфигурации — не читаются как источник значения ни на одном шаге; их
# присутствие обнаруживается `detect_legacy_config` и называется по имени
# (никогда по значению) в `legacy_config_notice`, а значения маскируются
# барьером `redact_secrets`.
_LEGACY_VARS = (
    "KTALK_SESSION_TOKEN",
    "KTALK_PERSONAL_API_KEY",
    "KTALK_REGISTRY_DB",
    "KTALK_BASE_URL",
    "KTALK_TOKEN_FILE",
)


class KTalkConfigError(Exception):
    """Требуемое значение конфигурации не задано ни одним читаемым источником
    (файл токена / `config.toml` после ADR-027)."""


def resolve_db_path(
    cli_db: str | None = None, host_config: "HostConfig | None" = None
) -> Path:
    """Resolve the registry DB path (ADR-013 §3 в редакции ADR-027):

    `--db` > `host_config.registry.db_path` (SA-003, discovery выполняется
    вызывающей стороной — `resolve_db_path` только использует уже готовый
    `HostConfig`) > машинный дефолт централизованного хранилища
    (`store.resolve_store_root`, FR-22). Среднего члена `KTALK_REGISTRY_DB`
    в приоритете больше нет — переменная снята ADR-027 целиком.

    Старый относительный дефолт `95_TRANSCRIPTS/.registry.db` (ADR-002) заменён
    машинным дефолтом вне cwd (ADR-013) — единственный оставшийся источник
    относительного пути в этой функции теперь `host_config`, если проект-хозяин
    явно объявляет относительный `registry.db_path`.

    Code review (epic-capability-pairing, Р4): `warn_if_sync_dir` (NFR-14 AC-2)
    обязана применяться к итоговому пути независимо от источника (ADR-013-spec
    §«Поток данных» п.4) — до этой правки вызывалась только в ветке машинного
    дефолта; `--db`/конфиг хозяина возвращали путь раньше.

    FR-23 AC-4/AC-5: относительный `registry.db_path` резолвится
    против `host_config.path.parent` (каталог, где найден `.ktalk.toml`), не
    против cwd вызывающего процесса — резолюция от cwd и есть исходный дефект
    («unable to open database file» при запуске не из корня проекта-хозяина).
    Абсолютный `db_path` используется как есть, каталог `.ktalk.toml` в
    резолюцию не участвует. `host_config.path is None` при относительном
    `db_path` — нарушение инварианта вызывающей стороны (в проде
    `discover_host_config`, SA-003, всегда заполняет `path`) — явное
    исключение, не тихий откат на cwd. `--db` вне области (BA-031) — резолюция
    от cwd для него остаётся конвенцией CLI.
    """
    from ktalk_cli.store import resolve_store_root, warn_if_sync_dir

    if cli_db:
        path = Path(cli_db)
        warn_if_sync_dir(path)
        return path
    if host_config is not None:
        configured = host_config.registry.get("db_path")
        if configured:
            path = Path(configured)
            if not path.is_absolute():
                if host_config.path is None:
                    raise KTalkConfigError(
                        f"Относительный registry.db_path ({configured!r}) в конфиге "
                        "хозяина требует известный каталог .ktalk.toml, а "
                        "host_config.path не задан — резолюция от текущего "
                        "рабочего каталога воспроизвела бы исходный дефект."
                    )
                path = host_config.path.parent / path
            warn_if_sync_dir(path)
            return path

    path = resolve_store_root() / "registry.db"
    warn_if_sync_dir(path)
    return path


class Settings(BaseSettings):
    """KTalk MCP server configuration (ADR-027: единый механизм конфигурации).

    Ни окружение (`KTALK_*`), ни `.env` в рабочем каталоге не читаются ни для
    одного поля — `settings_customise_sources` возвращает только
    `(init_settings,)`, а `env_file` из `model_config` снят тем же решением.
    Источники значений — файлы, записанные собственными командами пакета:
    токен (PAT) — файл токена (`ktalk token set`), адрес стенда —
    `config.toml` (`ktalk config set base-url`), оба подставляются
    `model_validator`'ами ниже.

    `.auth_credential` и `.base_url` — единственные точки, где отсутствие
    значения становится `KTalkConfigError` с точной командой восстановления
    (FR-E); текст отказа дополняется `legacy_config_notice`, если обнаружены
    заданные, но больше не читаемые переменные (FR-D).

    NFR-5 / security review (SEC-001): `ktalk_token` объявлен
    `Field(repr=False)` — pydantic по умолчанию печатает значения ВСЕХ полей
    в `repr(settings)`/`str(settings)` (в отличие от `AuthContext`, который уже
    маскирует себя явно), а это ровно тот текст, что мог бы случайно попасть в
    отладочный `print`/`logger.debug(settings)` или в текст будущего `ValidationError`.
    """

    ktalk_base_url: str | None = None
    ktalk_token: str | None = Field(default=None, repr=False)

    model_config = SettingsConfigDict()

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls,
        init_settings,
        env_settings,
        dotenv_settings,
        file_secret_settings,
    ):
        # ADR-027 п.2: ни окружение, ни .env не читаются ни для одного поля —
        # единственный источник инициализации модели — явные kwargs (в проде их
        # нет, все поля заполняются model_validator'ами ниже из файлов).
        return (init_settings,)

    @model_validator(mode="after")
    def _fall_back_to_token_file(self) -> "Settings":
        """Источник токена — файл `~/.config/ktalk-mcp/token` (token_file.py).

        Подставляется здесь, а не в `.auth_credential`, чтобы у файла была
        ровно одна точка входа в модель: всё остальное (`auth_credential`,
        барьер маскирования `redact_secrets`) продолжает читать одно поле и о
        существовании файла не знает. Явный kwargs (в проде не используется)
        сильнее файла. Значение файла — PAT (ADR-029): отставная session-форма
        читается как «пригодного значения нет» (Д2)."""
        if self.ktalk_token:
            return self
        from ktalk_cli.token_file import read_token

        token = read_token()
        if token:
            object.__setattr__(self, "ktalk_token", token)
        return self

    @model_validator(mode="after")
    def _fall_back_to_config_file(self) -> "Settings":
        """Источник адреса стенда — `config.toml` рядом с файлом токена
        (talk_config.py, ADR-027 п.1). Тот же приём, что и у токена выше."""
        if self.ktalk_base_url:
            return self
        from ktalk_cli.talk_config import read_base_url

        value = read_base_url()
        if value:
            object.__setattr__(self, "ktalk_base_url", value)
        return self

    @property
    def auth_credential(self) -> str:
        if self.ktalk_token:
            return self.ktalk_token
        raise KTalkConfigError(
            _with_legacy_notice(
                "Токен не задан: файла токена нет. Выпустите персональный токен "
                "доступа (Настройки Толка → раздел «API ключи» → «Выпустить "
                "ключ») и выполните `ktalk token set -` (см. README)."
            )
        )

    @property
    def base_url(self) -> str:
        if self.ktalk_base_url:
            return self.ktalk_base_url
        raise KTalkConfigError(
            _with_legacy_notice(
                "Адрес стенда не задан. Выполните `ktalk config set base-url "
                "<url>` (см. README)."
            )
        )


def detect_legacy_config() -> list[dict]:
    """Обнаружение снятых переменных (FR-D, ADR-027 п.3).

    Возвращает `[{"name": ..., "source": "окружение"|".env в рабочем каталоге"}]`
    — значения переменных в возврат не попадают ни в каком виде: `.env`
    читается построчно только по имени ключа, до `=`. Переменная, заданная и в
    окружении, и в `.env`, даёт одну запись (источник «окружение»). Строка
    `.env` без `=` не роняет детектор и не даёт ложного совпадения.
    """
    found = [{"name": n, "source": "окружение"} for n in _LEGACY_VARS if n in os.environ]
    seen = {f["name"] for f in found}
    dotenv = Path(".env")
    if dotenv.is_file():
        try:
            for line in dotenv.read_text(encoding="utf-8", errors="ignore").splitlines():
                stripped = line.strip()
                # Находка code-review: форма `export KEY=value` — типовая для
                # `.env`, подключаемого через `source .env` в конфигурации
                # оболочки (FR-D молчал об этом файле, а он как раз и поставлял
                # токен) — префикс `export ` перед именем не распознавался.
                if stripped.startswith("export "):
                    stripped = stripped[len("export "):].lstrip()
                key = stripped.split("=", 1)[0].strip()
                if key in _LEGACY_VARS and key not in seen:
                    found.append({"name": key, "source": ".env в рабочем каталоге"})
                    seen.add(key)
        except OSError:
            pass
    return found


def legacy_config_notice(found: list[dict] | None = None) -> str | None:
    """Текст уведомления о заданных, но больше не читаемых переменных — или
    `None`, когда обнаружить нечего (не пустая строка и не «всё чисто»).

    Формулировка зафиксирована ADR-027-spec дословно («заданы, но больше не
    читаются») — на неё опираются приёмочные тесты, это контракт, не свободный
    текст.
    """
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
    """Дополняет (не заменяет) текст отказа конфигурации уведомлением о
    снятых переменных, если такие обнаружены (FR-D: отказ называет и команду
    восстановления, и заданную, но не читаемую переменную)."""
    notice = legacy_config_notice()
    return message if notice is None else f"{message}\n{notice}"


def redact_secrets(text: str) -> str:
    """Барьер маскирования (NFR-5, ADR-003 «SecretRedactor», ранее спроектирован, но не
    вызывался ниоткуда — security review SEC-001).

    Ни `KTalkError`, ни `httpx`-обёртки этого проекта сегодня не строят текст ошибки из
    `request.url`/`request.headers`/`repr(request)` (проверено ревью) — секрет не должен
    появиться в тексте исключения. Это тем не менее последний рубеж на границе CLI: если
    секрет всё же попадёт в текст произвольного, не-`KTalkError`-исключения (например, из
    сторонней зависимости, которая не следует той же дисциплине), значение маскируется
    здесь перед печатью, а не полагается только на дисциплину каждого источника ошибки.

    ADR-027 (обобщение ADR-025 с одной переменной на пять): значение каждой из
    `_LEGACY_VARS` читается напрямую из окружения только ради маскирования —
    никогда не сохраняется отдельно от текста, который оно чистит, и не
    используется как credential/URL/путь.
    """
    try:
        settings = Settings()
    except Exception:  # noqa: BLE001 - барьер не должен сам стать новым источником отказа
        settings = None
    if settings is not None and settings.ktalk_token:
        text = text.replace(settings.ktalk_token, "***REDACTED***")
    for name in _LEGACY_VARS:
        value = os.environ.get(name)
        if value:
            text = text.replace(value, "***REDACTED***")
    return text
