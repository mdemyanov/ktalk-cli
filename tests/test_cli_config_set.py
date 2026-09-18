"""AT-design: ADR-027 — `ktalk config set base-url` и секция `talk` в `config show`.

Покрывает AC-1 контракта ADR-027-spec — сценарий «`ktalk config set base-url`
persists the value `ktalk config show` and every command read» спеки
`openspec/specs/cli-configuration-mechanism/spec.md`, плюс форму ответа
(ADR-027-spec §«Команда config»: `show --json` получает ключ `"talk"` верхнего
уровня рядом с ключами хост-конфига; текстовый режим печатает секцию `## Толк`
ПЕРЕД секциями `.ktalk.toml`).

Пирамида (контракт ADR-027-spec): integration — реальный CLI (`cli.main`),
реальная файловая система (временный `XDG_CONFIG_HOME` из `tests/conftest.py`).

Красные по замыслу: подкоманда `config set` не зарегистрирована в `build_parser`
(`cli.py` держит только `config show`) — `main(["config", "set", ...])` падает
`SystemExit(2)` argparse, что `_run_config_set` конвертирует в читаемый
`pytest.fail`; ключ `talk` в JSON-ответе `config show` отсутствует (KeyError);
секция `## Толк` в текстовом режиме не печатается.

Классы обязательного покрытия (контракт QA-author):
- **Испорченный/опечатанный ввод** — `config set base-url` с malformed URL:
  ненулевой код возврата, файл не создаётся (отказ до записи).
- **Замаскированный отказ** — N/A для этой команды: отсутствие значения
  диагностируется чтением (`config show`), а не записью; отдельный masked-класс
  для `config.toml` — `schema_version` — покрыт в `tests/test_talk_config.py`.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

_URL = "https://domain.ktalk.ru"


def _write_config_toml(base_url: str) -> Path:
    """Пишет валидный config.toml вручную — сетап не зависит от `config set`,
    который сам находится под тестом."""
    root = Path(os.environ["XDG_CONFIG_HOME"]) / "ktalk-mcp"
    root.mkdir(parents=True, exist_ok=True)
    path = root / "config.toml"
    path.write_text(
        f'schema_version = 1\n\n[talk]\nbase_url = "{base_url}"\n', encoding="utf-8"
    )
    return path


def _run_config_set(value: str) -> int:
    from ktalk_cli.cli import main

    try:
        return main(["config", "set", "base-url", value])
    except SystemExit as exc:
        pytest.fail(
            "`ktalk config set base-url` не зарегистрирован в build_parser "
            f"(SystemExit {exc.code}) — ADR-027 п.5 / spec §«Команда config»"
        )


def test_ac1_config_set_persists_and_every_command_reads_it(monkeypatch, tmp_path, capsys):
    """AC-1: записанное значение читают и `config show`, и любая команда через
    `Settings.base_url` (единственная точка чтения адреса после ADR-027)."""
    monkeypatch.delenv("KTALK_BASE_URL", raising=False)
    monkeypatch.chdir(tmp_path)

    rc = _run_config_set(_URL)
    assert rc == 0
    capsys.readouterr()

    from ktalk_cli.cli import main
    from ktalk_cli.config import Settings

    rc = main(["config", "show", "--json"])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert out["talk"]["base_url"] == _URL

    assert Settings().base_url == _URL


def test_ac1_config_show_json_carries_talk_key_alongside_host_keys(
    monkeypatch, tmp_path, capsys
):
    """Форма ответа (ADR-027 п.6): ключ `"talk"` верхнего уровня РЯДОМ с ключами
    хост-конфига — аддитивная правка, старые ключи не тронуты."""
    _write_config_toml(_URL)
    (tmp_path / ".ktalk.toml").write_text(
        '[registry]\ndb_path = "custom.db"\n', encoding="utf-8"
    )
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.chdir(tmp_path)

    from ktalk_cli.cli import main

    rc = main(["config", "show", "--json"])
    out = json.loads(capsys.readouterr().out)

    assert rc == 0
    assert out["talk"]["base_url"] == _URL
    assert out["registry"]["db_path"] == "custom.db"


def test_ac1_config_show_text_prints_tolk_section_before_host_sections(
    monkeypatch, tmp_path, capsys
):
    """Текстовый режим: новая секция `## Толк` печатается ПЕРЕД секциями
    `.ktalk.toml` (registry/directories/routing/integrations не переименованы)."""
    _write_config_toml(_URL)
    (tmp_path / ".ktalk.toml").write_text(
        '[registry]\ndb_path = "custom.db"\n', encoding="utf-8"
    )
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.chdir(tmp_path)

    from ktalk_cli.cli import main

    rc = main(["config", "show"])
    out = capsys.readouterr().out

    assert rc == 0
    assert "## Толк" in out
    assert _URL in out
    assert out.index("## Толк") < out.index("## registry")


@pytest.mark.parametrize("bad", ["notaurl", "ftp://domain.ktalk.ru"])
def test_ac1_config_set_rejects_malformed_url_before_write(bad, monkeypatch, tmp_path):
    """Malformed/mistyped input: ненулевой код возврата, `config.toml` не
    появляется — отказ ДО записи, не полузаписанный файл."""
    monkeypatch.chdir(tmp_path)

    rc = _run_config_set(bad)

    assert rc != 0
    config_toml = Path(os.environ["XDG_CONFIG_HOME"]) / "ktalk-mcp" / "config.toml"
    assert not config_toml.exists()
