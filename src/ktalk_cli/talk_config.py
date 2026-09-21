"""Машинный `config.toml` оператора — единственный источник адреса стенда (ADR-027).

Аналог `token_file.py` по роли, не по объёму: один файл `${XDG_CONFIG_HOME:-
~/.config}/ktalk-mcp/config.toml`, одна TOML-секция `[talk]`, один ключ `base_url`.
Значение не секрет (адрес контура), поэтому права файла `0644` — `0600` файла
токена здесь не прецедент; каталог общий с токеном и создаётся `0700`, как в
`token_file.write_token`.

`schema_version = 1` верхнего уровня читается ДО секций: неизвестная (большая
поддерживаемой) версия — `KTalkConfigError`, называющий файл и найденную версию,
не тихий игнор незнакомых ключей. Будущая миграция схемы ветвится на
`_migrate_v{N}_to_v{N+1}` по этому полю, как только появится второе поле.

Файл пишется только командой `ktalk config set base-url <url>` — чтение никогда
не производит записи (FR-E).
"""

from __future__ import annotations

import os
import tomllib
import unicodedata
import urllib.parse
from pathlib import Path

from ktalk_cli.config import KTalkConfigError
from ktalk_cli.fs_guard import refuse_symlinked_parent

_SCHEMA_VERSION = 1


def config_path() -> Path:
    """`${XDG_CONFIG_HOME:-~/.config}/ktalk-mcp/config.toml` — без переменной-
    переопределения (аналог снятой `KTALK_TOKEN_FILE`); XDG — платформенная
    конвенция, не переменная пакета."""
    xdg_config_home = os.environ.get("XDG_CONFIG_HOME") or None
    root = Path(xdg_config_home) if xdg_config_home else Path.home() / ".config"
    return root / "ktalk-mcp" / "config.toml"


def read_base_url() -> str | None:
    """Значение `[talk].base_url` или `None`.

    Файла нет — `None` (как `token_file.read_token()`), не ошибка. Ключ
    отсутствует или пуст — тоже `None`: отсутствие значения — не повод для
    дефолта (дефолт-фальшдомен и есть снятый дефект FR-B). Неизвестная
    `schema_version` и нечитаемый TOML — `KTalkConfigError` с именем файла.
    """
    path = config_path()
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise KTalkConfigError(
            f"Файл конфигурации {path} не читается как TOML ({exc}) — "
            "перезапишите его командой `ktalk config set base-url <url>`."
        ) from exc
    version = data.get("schema_version", _SCHEMA_VERSION)
    if not isinstance(version, int) or isinstance(version, bool) or version > _SCHEMA_VERSION:
        raise KTalkConfigError(
            f"Файл конфигурации {path} написан по неизвестной версии схемы "
            f"(schema_version = {version!r}, поддерживается <= {_SCHEMA_VERSION}) — "
            "обновите пакет или перезапишите файл командой "
            "`ktalk config set base-url <url>`."
        )
    value = data.get("talk", {}).get("base_url")
    if not isinstance(value, str):
        return None
    return value.strip() or None


def write_base_url(value: str) -> Path:
    """Пишет `base_url` с правами `0644` в каталоге `0700` и возвращает путь.

    Тот же `os.replace`-паттерн, что `token_file.write_token`: параллельно
    читающий процесс видит либо старый файл целиком, либо новый целиком.

    Валидация до записи: схема http(s), непустой netloc, ни одного control-
    символа (< 0x20, включая `\\n`/`\\r`/`\\t`) — иначе `ValueError` с текстом,
    НЕ содержащим само значение (симметрично проверке токена: буфер обмена мог
    содержать чужое значение). Control-символ без этой проверки проходит
    `urlparse` и портит TOML-документ на диске (security review ADR-027,
    находка Major): значение отклоняется здесь, ДО записи, файл не появляется.
    """
    candidate = value.strip()
    # Находка code-review: `ord(ch) < 0x20` пропускала DEL (U+007F) и C1
    # (U+0080-U+009F) — значение с таким символом проходило дальше и портило
    # TOML-документ на диске. `unicodedata.category(ch) == "Cc"` покрывает весь
    # диапазон control-символов (C0 и C1, включая DEL) одним условием.
    if any(unicodedata.category(ch) == "Cc" for ch in candidate):
        raise ValueError(
            "Адрес стенда не должен содержать управляющие символы (перевод "
            "строки, таб и т.п.). Значение не записано."
        )
    parsed = urllib.parse.urlparse(candidate)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(
            "Адрес стенда должен быть абсолютным URL со схемой http или https "
            "и непустым хостом. Значение не записано."
        )

    path = config_path()
    refuse_symlinked_parent(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.parent.chmod(0o700)

    escaped = candidate.replace("\\", "\\\\").replace('"', '\\"')
    content = f'schema_version = {_SCHEMA_VERSION}\n\n[talk]\nbase_url = "{escaped}"\n'

    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    os.replace(tmp, path)
    path.chmod(0o644)
    return path
