"""AT-design: ADR-027 — модуль `talk_config.py` (машинный `config.toml` оператора).

Покрывает `openspec/specs/cli-configuration-mechanism/spec.md`, требование
«The workspace address resolves from a machine config file, not from an environment
variable» — файловый слой: путь, чтение, запись, версия схемы. Источник решений:
`content/40-architecture/ADR-027-unified-config-and-honest-sync-spec.md`
§«Схема config.toml» (путь `${XDG_CONFIG_HOME:-~/.config}/ktalk-mcp/config.toml`,
права 0644 в каталоге 0700, `schema_version` читается ДО секций, запись через
`os.replace` поверх временного файла).

Пирамида (контракт ADR-027-spec): unit/integration — реальная файловая система
(временный `XDG_CONFIG_HOME` из `tests/conftest.py`), без сети.

Красные по замыслу: модуля `ktalk_cli.talk_config` не существует — каждый тест
падает на `ModuleNotFoundError` внутри тела (ленивый импорт, как принято в этом
пакете: `test_reconciliation.py`, `test_calendar.py`), сьюта собирается без ошибок
коллекции. Причина падения — отсутствующий модуль/имя, не синтаксис.

Классы обязательного покрытия (контракт QA-author):
- **Испорченный/опечатанный ввод** — `write_base_url` с не-http(s) схемой или
  пустым netloc: `ValueError` текстом, НЕ содержащим само значение (симметрично
  проверке токена, ADR-027-spec §«Схема config.toml»).
- **Замаскированный отказ** — `schema_version` выше поддерживаемой: явный
  `KTalkConfigError`, называющий файл и найденную версию, — не тихий игнор
  незнакомых ключей (edge case контракта ADR-027-spec).
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

_URL = "https://domain.ktalk.ru"


def _write_config_toml(text: str) -> Path:
    """Пишет config.toml напрямую (не через `write_base_url` — тот сам под тестом)."""
    root = Path(os.environ["XDG_CONFIG_HOME"]) / "ktalk-mcp"
    root.mkdir(parents=True, exist_ok=True)
    path = root / "config.toml"
    path.write_text(text, encoding="utf-8")
    return path


# --- путь и чтение ------------------------------------------------------------


def test_config_path_resolves_under_xdg_config_home(monkeypatch, tmp_path):
    """AC-5 (файловая половина): `config.toml` живёт рядом с файлом токена —
    в `${XDG_CONFIG_HOME}/ktalk-mcp/`, не в cwd и не в `~/.config` напрямую."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))

    from ktalk_cli.talk_config import config_path

    assert config_path() == tmp_path / "ktalk-mcp" / "config.toml"


def test_read_base_url_returns_none_when_file_missing():
    """`read_base_url` → None, когда файла нет — как `token_file.read_token()`
    (ADR-027-spec: «файла нет … — None»), не ошибка."""
    from ktalk_cli.talk_config import read_base_url

    assert read_base_url() is None


def test_read_base_url_returns_none_when_key_absent():
    """Файл валидной схемы без `[talk].base_url` — None, не ошибка и не выдуманное
    значение (masked-failure класс: отсутствие ключа — не повод для дефолта)."""
    _write_config_toml('schema_version = 1\n\n[talk]\n# base_url не объявлен\n')

    from ktalk_cli.talk_config import read_base_url

    assert read_base_url() is None


# --- запись -------------------------------------------------------------------


def test_write_then_read_roundtrip():
    """AC-1 (файловая половина): записанное значение читается обратно байт-в-байт."""
    from ktalk_cli.talk_config import read_base_url, write_base_url

    write_base_url(_URL)

    assert read_base_url() == _URL


def test_write_base_url_creates_file_0644_in_directory_0700():
    """Права `0644` (значение не секрет), каталог `0700` — как у токена
    (ADR-027-spec §«Схема config.toml»)."""
    from ktalk_cli.talk_config import write_base_url

    path = write_base_url(_URL)

    assert stat.S_IMODE(path.stat().st_mode) == 0o644
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700


@pytest.mark.parametrize("bad", ["notaurl", "ftp://domain.ktalk.ru", "https://"])
def test_write_base_url_rejects_malformed_url_without_echoing_value(bad):
    """Malformed/mistyped input: схема не http(s) или пустой netloc → `ValueError`.

    Текст называет правило, а не само значение (симметрично проверке токена:
    значение могло быть чужим секретом из буфера обмена, ADR-027-spec)."""
    from ktalk_cli.talk_config import write_base_url

    with pytest.raises(ValueError) as exc_info:
        write_base_url(bad)

    assert bad not in str(exc_info.value)


# --- версия схемы (edge case контракта) ----------------------------------------


def test_e1_unknown_schema_version_fails_naming_file_and_found_version():
    """Edge case контракта ADR-027-spec: `schema_version = 99` → `KTalkConfigError`,
    называющий файл и найденную версию, — не тихий игнор незнакомых полей."""
    path = _write_config_toml('schema_version = 99\n\n[talk]\nbase_url = "https://x.ktalk.ru"\n')

    from ktalk_cli.talk_config import read_base_url

    from ktalk_cli.config import KTalkConfigError

    with pytest.raises(KTalkConfigError) as exc_info:
        read_base_url()

    assert "99" in str(exc_info.value)
    assert str(path) in str(exc_info.value)
