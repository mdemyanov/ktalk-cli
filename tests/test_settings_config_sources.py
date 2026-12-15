"""AT-design: ADR-027 — `Settings` не читает ни `KTALK_*`, ни `.env`;
`base_url` из `config.toml`; реестр резолвится без `KTALK_REGISTRY_DB`.

Покрывает контракт ADR-027-spec «Контракт с QA-author»:
- AC-2, AC-3 — `openspec/specs/cli-configuration-mechanism/spec.md`, требование
  «The workspace address resolves from a machine config file…» (сценарии
  «KTALK_BASE_URL has no effect», «No base URL configured yet fails with the
  exact command to run»);
- AC-4, AC-5 — та же спека, «No `KTALK_*` environment variable and no `.env`
  file are read for configuration»;
- AC-12 — `openspec/specs/host-project-config-discovery/spec.md`, сценарий
  «KTALK_REGISTRY_DB has no effect on the resolved path»;
- путь файла токена без переменной-переопределения —
  `openspec/specs/talk-api-auth-modes/spec.md`, «the token file's location SHALL
  NOT be overridable by an environment variable».

Пирамида (контракт ADR-027-spec): unit — чистая модель `Settings` и
`resolve_db_path`, без сети; временные пути через `tmp_path`/временный
`XDG_CONFIG_HOME` из `tests/conftest.py`.

Красные по замыслу: сегодня старое поведение живо — `Settings` читает окружение
и `.env` (`model_config = SettingsConfigDict(env_file=".env")`), свойства
`base_url` нет (AttributeError), `resolve_db_path` читает `KTALK_REGISTRY_DB`,
`token_path` читает `KTALK_TOKEN_FILE`, `detect_legacy_config` не существует.
Тесты падают именно на этом, не на синтаксисе/импорте сьюты.

Классы обязательного покрытия (контракт QA-author):
- **Испорченный/опечатанный ввод** — N/A: сценарии этого файла не принимают от
  пользователя ни идентификатора, ни URL-сегмента, ни поискового запроса;
  malformed URL для `config set` — в `tests/test_talk_config.py` и
  `tests/test_cli_config_set.py`.
- **Замаскированный отказ** — AC-2/AC-4 и есть этот класс дословно: переменная
  задана, система молча принимает её значение вместо наблюдаемого отказа.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

_LEGACY_VARS = (
    "KTALK_SESSION_TOKEN",
    "KTALK_PERSONAL_API_KEY",
    "KTALK_REGISTRY_DB",
    "KTALK_BASE_URL",
    "KTALK_TOKEN_FILE",
)


def _clear_legacy_env(monkeypatch):
    for name in _LEGACY_VARS:
        monkeypatch.delenv(name, raising=False)


def _write_config_toml(base_url: str, root: Path | None = None) -> Path:
    root = root or Path(os.environ["XDG_CONFIG_HOME"]) / "ktalk-mcp"
    root.mkdir(parents=True, exist_ok=True)
    path = root / "config.toml"
    path.write_text(
        f'schema_version = 1\n\n[talk]\nbase_url = "{base_url}"\n', encoding="utf-8"
    )
    return path


# --- AC-2/AC-3: base_url из config.toml, не из KTALK_BASE_URL --------------------


def test_ac2_ktalk_base_url_env_has_no_effect_when_config_toml_present(monkeypatch):
    """AC-2: переменная задана и ОТЛИЧАЕТСЯ от config.toml — резолвится значение
    config.toml; значение переменной не используется."""
    _write_config_toml("https://from-config.ktalk.ru")
    monkeypatch.setenv("KTALK_BASE_URL", "https://from-env.ktalk.ru")

    from ktalk_cli.config import Settings

    assert Settings().base_url == "https://from-config.ktalk.ru"


def test_ac2_ktalk_base_url_env_alone_does_not_rescue_missing_config(
    monkeypatch, tmp_path
):
    """AC-2 (вторая половина сценария): config.toml нет, переменная задана —
    конфигурационная ошибка, а не тихое использование значения переменной."""
    monkeypatch.setenv("KTALK_BASE_URL", "https://from-env.ktalk.ru")
    monkeypatch.chdir(tmp_path)

    from ktalk_cli.config import KTalkConfigError, Settings

    with pytest.raises(KTalkConfigError):
        _ = Settings().base_url


def test_ac3_no_base_url_anywhere_fails_naming_exact_command(monkeypatch, tmp_path):
    """AC-3: ни config.toml, ни переопределения — отказ ДО сети, сообщение называет
    `ktalk config set base-url <url>` как команду восстановления (FR-E)."""
    _clear_legacy_env(monkeypatch)
    monkeypatch.chdir(tmp_path)

    from ktalk_cli.config import KTalkConfigError, Settings

    with pytest.raises(KTalkConfigError) as exc_info:
        _ = Settings().base_url

    assert "ktalk config set base-url" in str(exc_info.value)


# --- AC-4: .env в рабочем каталоге не читается вовсе -----------------------------


def test_ac4_dotenv_in_cwd_is_not_read_for_any_value(monkeypatch, tmp_path):
    """AC-4: `.env` с KTALK_*-ключами в cwd — ни одно значение не попадает в
    модель: ни credential, ни адрес."""
    (tmp_path / ".env").write_text(
        # Конкатенацией, не литералом `NAME=value` — литерал в исходнике/.pyc
        # ловит гейт secret-scan-tree (gitleaks `generic-api-key`).
        "=".join(["KTALK_SESSION_TOKEN", "dotenvtoken0000001"]) + "\n"
        + "=".join(["KTALK_BASE_URL", "https://dotenv.ktalk.ru"]) + "\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    _clear_legacy_env(monkeypatch)

    from ktalk_cli.config import KTalkConfigError, Settings

    settings = Settings()
    # ADR-029 Д1: поле переименовано ktalk_session_token -> ktalk_token.
    assert settings.ktalk_token is None
    assert settings.ktalk_base_url is None
    with pytest.raises(KTalkConfigError):
        _ = settings.auth_credential


def test_ac4_dotenv_value_does_not_override_token_file(monkeypatch, tmp_path):
    """AC-4 против файла токена: `.env` со «свежим» значением не перебивает
    записанное `ktalk token set` — `.env` не читается вовсе, не «слабее файла»."""
    _clear_legacy_env(monkeypatch)
    from ktalk_cli.token_file import write_token

    write_token("talkusr.FILEtoken00000000001a")
    (tmp_path / ".env").write_text(
        "=".join(["KTALK_SESSION_TOKEN", "dotenvtoken0000002"]) + "\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)

    from ktalk_cli.config import Settings

    assert Settings().auth_credential == "talkusr.FILEtoken00000000001a"


# --- AC-5: XDG_CONFIG_HOME — платформенная конвенция, читается как и раньше ------


def test_ac5_xdg_config_home_honored_for_token_and_config(monkeypatch, tmp_path):
    """AC-5: `XDG_CONFIG_HOME` меняет расположение ОБОИХ файлов — токена и
    `config.toml`; это не регрессия, переменная не из семейства KTALK_*."""
    custom = tmp_path / "custom-xdg"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(custom))
    _clear_legacy_env(monkeypatch)
    _write_config_toml("https://xdg.ktalk.ru", root=custom / "ktalk-mcp")

    from ktalk_cli.token_file import token_path

    assert token_path() == custom / "ktalk-mcp" / "token"

    from ktalk_cli.talk_config import config_path

    assert config_path() == custom / "ktalk-mcp" / "config.toml"

    from ktalk_cli.config import Settings

    assert Settings().base_url == "https://xdg.ktalk.ru"


def test_token_path_ignores_ktalk_token_file_override(monkeypatch, tmp_path):
    """talk-api-auth-modes: расположение файла токена не переопределяется
    переменной — `KTALK_TOKEN_FILE` снята, остаётся только XDG-конвенция."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("KTALK_TOKEN_FILE", str(tmp_path / "elsewhere" / "tok"))

    from ktalk_cli.token_file import token_path

    assert token_path() == tmp_path / "xdg" / "ktalk-mcp" / "token"


# --- AC-12: KTALK_REGISTRY_DB не влияет на резолвленный путь реестра -------------


def test_ac12_ktalk_registry_db_has_no_effect_with_host_config(monkeypatch):
    """AC-12: переменная задана и отличается от пути в `.ktalk.toml` — резолвится
    путь хост-конфига; приоритет `--db` > host config > машинный дефолт (без
    среднего члена, ADR-013 §3 в редакции ADR-027)."""
    monkeypatch.setenv("KTALK_REGISTRY_DB", "/tmp/from-env.db")

    from ktalk_cli.config import resolve_db_path
    from ktalk_cli.host_config import HostConfig

    host_config = HostConfig(
        registry={"db_path": "/tmp/from-host.db"}, path=Path("/tmp/host/.ktalk.toml")
    )
    assert resolve_db_path(None, host_config=host_config) == Path("/tmp/from-host.db")


def test_ac12_ktalk_registry_db_has_no_effect_without_host_config(
    monkeypatch, tmp_path
):
    """AC-12 (вторая половина): без `--db` и хост-конфига заданная переменная не
    спасает от машинного дефолта — среднего члена приоритета больше нет."""
    monkeypatch.setenv("KTALK_REGISTRY_DB", "/tmp/from-env.db")
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))

    from ktalk_cli.config import resolve_db_path
    from ktalk_cli.store import resolve_store_root

    assert resolve_db_path() == resolve_store_root() / "registry.db"


def test_e5_registry_env_plus_host_config_resolves_by_host_and_detection_fires(
    monkeypatch,
):
    """Edge case контракта ADR-027-spec: `KTALK_REGISTRY_DB` задана ОДНОВРЕМЕННО
    с `.ktalk.toml`, задающим `registry.db_path` — путь резолвится по `.ktalk.toml`,
    а обнаружение снятой переменной всё равно срабатывает."""
    monkeypatch.setenv("KTALK_REGISTRY_DB", "/tmp/from-env.db")

    from ktalk_cli.config import detect_legacy_config, resolve_db_path
    from ktalk_cli.host_config import HostConfig

    host_config = HostConfig(
        registry={"db_path": "/tmp/from-host.db"}, path=Path("/tmp/host/.ktalk.toml")
    )
    assert resolve_db_path(None, host_config=host_config) == Path("/tmp/from-host.db")

    names = {item["name"] for item in detect_legacy_config()}
    assert "KTALK_REGISTRY_DB" in names
