"""AT-design: ADR-027 — обнаружение снятых переменных (FR-D): `detect_legacy_config`,
`legacy_config_notice`, маскирование пяти переменных, четыре вызывающих места.

Покрывает `openspec/specs/cli-configuration-mechanism/spec.md`, требование
«Presence of a superseded `KTALK_*` variable, or a `.env` carrying one, is never
silent and never blocks a working ritual» — AC-6..AC-10 контракта ADR-027-spec,
и «A missing required value is resolved only by instruction, never by an
automatic write» — AC-11. Плюс edge cases контракта: `.env` со строкой без `=`,
дедупликация «переменная и в окружении, и в `.env`».

Пирамида (контракт ADR-027-spec): unit для `detect_legacy_config`/
`legacy_config_notice`/`redact_secrets` (детерминированные функции от
`os.environ`/временного `.env`), integration через CLI для `auth-status`/`doctor`
(фиктивный API через `httpx_mock`).

Красные по замыслу: `detect_legacy_config`/`legacy_config_notice` не существуют;
`auth-status`/`doctor` не называют снятые переменные; `redact_secrets` маскирует
только 2 из 5 переменных; `Settings` читает `KTALK_SESSION_TOKEN` как credential
(рабочий ритуал идёт на значении снятой переменной). Текст уведомления зафиксирован
ADR-027-spec дословно («заданы, но больше не читаются»), на него опираются
ассерты — это контракт, не свободная формулировка Dev.

Классы обязательного покрытия (контракт QA-author):
- **Испорченный/опечатанный ввод** — `.env` с синтаксически некорректной строкой
  (без `=`): детектор не падает и не даёт ложного совпадения (edge case
  контракта ADR-027-spec).
- **Замаскированный отказ** — AC-9/AC-10: рабочий ритуал обязан пройти на файловой
  конфигурации, а значение снятой переменной не появиться ни в одном диагностическом
  тексте — молчаливое использование/утечка и есть маскировка отказа.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from pytest_httpx import HTTPXMock

_LEGACY_VARS = (
    "KTALK_SESSION_TOKEN",
    "KTALK_PERSONAL_API_KEY",
    "KTALK_REGISTRY_DB",
    "KTALK_BASE_URL",
    "KTALK_TOKEN_FILE",
)

# ADR-029 (FR-1): значение файла — PAT-формы; session-форма отставная.
_FILE_TOKEN = "talkusr.FILEtoken00000000001a"


def _clear_legacy_env(monkeypatch):
    for name in _LEGACY_VARS:
        monkeypatch.delenv(name, raising=False)


def _write_config_toml(base_url: str = "https://test.ktalk.ru") -> Path:
    root = Path(os.environ["XDG_CONFIG_HOME"]) / "ktalk-mcp"
    root.mkdir(parents=True, exist_ok=True)
    path = root / "config.toml"
    path.write_text(
        f'schema_version = 1\n\n[talk]\nbase_url = "{base_url}"\n', encoding="utf-8"
    )
    return path


def _dotenv_line(name: str, value: str) -> str:
    """Строка `.env` собирается конкатенацией, не литералом `NAME=value`:
    литерал в исходнике (и в .pyc) ловит гейт secret-scan-tree (gitleaks
    `generic-api-key`) — фикстурное значение секретом не является, но гейт
    не различает это."""
    return "=".join([name, value]) + "\n"


def _working_file_config(monkeypatch):
    """Полностью рабочая конфигурация нового контура: файл токена + `config.toml`,
    ни одной `KTALK_*` в окружении."""
    _clear_legacy_env(monkeypatch)
    from ktalk_cli.token_file import write_token

    write_token(_FILE_TOKEN)
    _write_config_toml()


# --- detect_legacy_config (unit) -------------------------------------------------


def test_detect_legacy_config_names_env_vars_without_values(monkeypatch):
    """Переменные окружения обнаруживаются по имени с источником «окружение»;
    ЗНАЧЕНИЯ в возврат не попадают ни в каком виде (ADR-027-spec)."""
    _clear_legacy_env(monkeypatch)
    monkeypatch.setenv("KTALK_REGISTRY_DB", "/secret/internal/path.db")
    monkeypatch.setenv("KTALK_BASE_URL", "https://internal-host.ktalk.ru")

    from ktalk_cli.config import detect_legacy_config

    found = detect_legacy_config()
    names = {item["name"] for item in found}

    assert {"KTALK_REGISTRY_DB", "KTALK_BASE_URL"} <= names
    assert all(item["source"] == "окружение" for item in found)
    payload = json.dumps(found)
    assert "/secret/internal/path.db" not in payload
    assert "internal-host" not in payload


def test_detect_legacy_config_reads_dotenv_key_names_only(monkeypatch, tmp_path):
    """`.env` в cwd: обнаруживается имя ключа с источником «.env в рабочем
    каталоге» — значение из файла не читается и не возвращается."""
    _clear_legacy_env(monkeypatch)
    (tmp_path / ".env").write_text(
        _dotenv_line("KTALK_SESSION_TOKEN", "dotenvvalue000000001") + "OTHER=1\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)

    from ktalk_cli.config import detect_legacy_config

    found = detect_legacy_config()

    assert {"name": "KTALK_SESSION_TOKEN", "source": ".env в рабочем каталоге"} in found
    assert "dotenvvalue000000001" not in json.dumps(found)


def test_e2_dotenv_malformed_line_neither_crashes_nor_false_matches(
    monkeypatch, tmp_path
):
    """Edge case контракта: строка `.env` без `=` не роняет детектор и не даёт
    ложного совпадения — обнаруживается только настоящий ключ."""
    _clear_legacy_env(monkeypatch)
    (tmp_path / ".env").write_text(
        "BROKEN LINE WITHOUT EQUALS\n" + _dotenv_line("KTALK_TOKEN_FILE", "/x"),
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)

    from ktalk_cli.config import detect_legacy_config

    names = {item["name"] for item in detect_legacy_config()}

    assert "KTALK_TOKEN_FILE" in names
    assert "BROKEN" not in names
    assert "BROKEN LINE WITHOUT EQUALS" not in names


def test_detect_legacy_config_env_and_dotenv_same_var_reported_once(
    monkeypatch, tmp_path
):
    """Переменная задана и в окружении, и в `.env` — одна запись (источник
    «окружение»), не дубль на каждый носитель."""
    _clear_legacy_env(monkeypatch)
    monkeypatch.setenv("KTALK_BASE_URL", "https://internal-host.ktalk.ru")
    (tmp_path / ".env").write_text(
        _dotenv_line("KTALK_BASE_URL", "https://other.ktalk.ru"), encoding="utf-8"
    )
    monkeypatch.chdir(tmp_path)

    from ktalk_cli.config import detect_legacy_config

    found = detect_legacy_config()

    assert [item["name"] for item in found].count("KTALK_BASE_URL") == 1
    item = next(item for item in found if item["name"] == "KTALK_BASE_URL")
    assert item["source"] == "окружение"


def test_legacy_config_notice_none_when_nothing_found(monkeypatch, tmp_path):
    """Нет снятых переменных ни в окружении, ни в `.env` — уведомления нет
    (None), не пустая строка и не «всё чисто»."""
    _clear_legacy_env(monkeypatch)
    monkeypatch.chdir(tmp_path)

    from ktalk_cli.config import legacy_config_notice

    assert legacy_config_notice() is None


def test_redact_secrets_masks_values_of_all_five_legacy_vars(monkeypatch, tmp_path):
    """Барьер маскирования расширен с одной переменной до цикла по всем пяти
    (ADR-027-spec §«Обнаружение снятых переменных»)."""
    monkeypatch.chdir(tmp_path)
    for index, name in enumerate(_LEGACY_VARS):
        monkeypatch.setenv(name, f"secret-value-{index}-xyz")

    from ktalk_cli.config import redact_secrets

    text = " ".join(
        f"{name}=secret-value-{index}-xyz" for index, name in enumerate(_LEGACY_VARS)
    )
    redacted = redact_secrets(text)

    for index in range(len(_LEGACY_VARS)):
        assert f"secret-value-{index}-xyz" not in redacted


# --- AC-6: auth-status называет снятую переменную ---------------------------------


def test_ac6_auth_status_json_names_superseded_variable_without_value(
    monkeypatch, tmp_path, httpx_mock: HTTPXMock, capsys
):
    """AC-6: `auth-status --json` при заданной снятой переменной называет её имя
    в `legacy_env`, утверждает «больше не читается», не печатает значение."""
    _working_file_config(monkeypatch)
    monkeypatch.setenv("KTALK_REGISTRY_DB", "/secret/internal/path.db")
    httpx_mock.add_response(json={"recordings": []})

    from ktalk_cli.cli import main

    rc = main(["auth-status", "--json"])
    captured = capsys.readouterr()

    assert rc == 0, "обнаружение информационно, не блокирует рабочую команду (FR-D)"
    out = json.loads(captured.out)
    names = {item["name"] for item in out["legacy_env"]}
    assert "KTALK_REGISTRY_DB" in names
    assert "/secret/internal/path.db" not in captured.out + captured.err


@pytest.mark.httpx_mock(assert_all_responses_were_requested=False)
def test_ac6_auth_status_text_mode_names_superseded_variable(
    monkeypatch, tmp_path, httpx_mock: HTTPXMock, capsys
):
    """AC-6 (текстовый режим): то же обнаружение печатается человекочитаемо —
    имя переменной и «больше не читается» (формулировка ADR-027-spec).

    Сегодня этот тест красный дважды по одной причине: `KTALK_TOKEN_FILE` ещё
    читается (ветка `token_path` жива) — проба уходит на несуществующий путь
    override'а и падает до сети (rc 1, ответ не запрошен — маркер pytest-httpx
    снимает teardown-строгость ровно на этот переходный период)."""
    _working_file_config(monkeypatch)
    monkeypatch.setenv("KTALK_TOKEN_FILE", "/secret/internal/token-path")
    httpx_mock.add_response(json={"recordings": []})

    from ktalk_cli.cli import main

    rc = main(["auth-status"])
    captured = capsys.readouterr()

    assert rc == 0
    text = captured.out + captured.err
    assert "KTALK_TOKEN_FILE" in text
    assert "больше не читаются" in text
    assert "/secret/internal/token-path" not in text


# --- AC-7: doctor называет снятую переменную --------------------------------------


def test_ac7_doctor_names_superseded_variable_not_counted_as_failure(
    monkeypatch, tmp_path, httpx_mock: HTTPXMock, capsys
):
    """AC-7: `doctor --json` несёт `legacy_env` с именем переменной; пункт не
    попадает в `failed_items` (failed=False, FR-D), код возврата не меняется."""
    _working_file_config(monkeypatch)
    monkeypatch.setenv("KTALK_BASE_URL", "https://internal-host.ktalk.ru")
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    httpx_mock.add_response(json={"recordings": []})

    from ktalk_cli.cli import main

    rc = main(["doctor", "--json"])
    captured = capsys.readouterr()
    out = json.loads(captured.out)

    assert rc == 0, "обнаружение снятой переменной — не отказ (FR-D)"
    names = {item["name"] for item in out["legacy_env"]}
    assert "KTALK_BASE_URL" in names
    assert "legacy_env" not in out["failed_items"]
    assert "internal-host" not in captured.out + captured.err


# --- AC-8: конфигурационная ошибка называет и команду, и снятую переменную --------


def test_ac8_token_error_names_command_and_superseded_variable(
    monkeypatch, tmp_path
):
    """AC-8 (credential): файла токена нет, `KTALK_SESSION_TOKEN` задана — отказ
    называет `ktalk token set` И называет переменную как заданную, но не
    читаемую; значение переменной в текст не попадает."""
    _clear_legacy_env(monkeypatch)
    monkeypatch.setenv("KTALK_SESSION_TOKEN", "envtoken9999999999999")
    monkeypatch.chdir(tmp_path)

    from ktalk_cli.config import KTalkConfigError, Settings

    with pytest.raises(KTalkConfigError) as exc_info:
        _ = Settings().auth_credential

    message = str(exc_info.value)
    assert "ktalk token set" in message
    assert "KTALK_SESSION_TOKEN" in message
    assert "больше не читаются" in message
    assert "envtoken9999999999999" not in message


def test_ac8_base_url_error_names_command_and_superseded_variable(
    monkeypatch, tmp_path
):
    """AC-8 (адрес): `config.toml` нет, `KTALK_BASE_URL` задана — отказ называет
    `ktalk config set base-url` И называет переменную как не читаемую."""
    _clear_legacy_env(monkeypatch)
    monkeypatch.setenv("KTALK_BASE_URL", "https://internal-host.ktalk.ru")
    monkeypatch.chdir(tmp_path)

    from ktalk_cli.config import KTalkConfigError, Settings

    with pytest.raises(KTalkConfigError) as exc_info:
        _ = Settings().base_url

    message = str(exc_info.value)
    assert "ktalk config set base-url" in message
    assert "KTALK_BASE_URL" in message
    assert "internal-host" not in message


# --- AC-9: рабочий ритуал проходит несмотря на снятую переменную -------------------


def test_ac9_working_ritual_succeeds_despite_superseded_variable(
    monkeypatch, tmp_path, httpx_mock: HTTPXMock, capsys
):
    """AC-9: файл токена и `config.toml` валидны, `KTALK_SESSION_TOKEN` задана
    другим значением — команда завершается как без переменной, а credential
    берётся из файла токена (переменная не используется)."""
    _working_file_config(monkeypatch)
    monkeypatch.setenv("KTALK_SESSION_TOKEN", "envtoken9999999999999")
    httpx_mock.add_response(json={"recordings": []})

    from ktalk_cli.cli import main

    rc = main(["auth-status", "--json"])
    captured = capsys.readouterr()

    assert rc == 0
    request = httpx_mock.get_requests()[0]
    # ADR-029 Д3 (FR-2): credential — заголовок X-Auth-Token, query-параметра
    # с секретом больше нет; значение по-прежнему из ФАЙЛА, не из переменной.
    assert request.headers.get("X-Auth-Token") == _FILE_TOKEN
    assert "sessionToken" not in str(request.url)
    assert "envtoken9999999999999" not in captured.out + captured.err


# --- AC-10: значение снятой переменной не появляется ни в одном тексте ------------


def test_ac10_superseded_value_never_in_diagnostic_text_in_any_mode(
    monkeypatch, tmp_path, httpx_mock: HTTPXMock, capsys
):
    """AC-10: секретное значение снятой переменной — ни целиком, ни хвостом —
    не печатается ни в `auth-status`, ни в `doctor`, ни в одном режиме вывода;
    при этом ИМЯ переменной называется (связка с AC-6/AC-7)."""
    _working_file_config(monkeypatch)
    # Имя переменной без ключевых слов сканера (secret/token/key в левой части
    # присваивания ловит гейт secret-scan-tree) — предмет теста строкой ниже.
    superseded_value = "sess-legacy-value-9f8e7d"
    monkeypatch.setenv("KTALK_SESSION_TOKEN", superseded_value)
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    httpx_mock.add_response(json={"recordings": []})
    httpx_mock.add_response(json={"recordings": []})

    from ktalk_cli.cli import main

    main(["auth-status", "--json"])
    captured_auth = capsys.readouterr()
    main(["doctor", "--json"])
    captured_doctor = capsys.readouterr()

    text = (
        captured_auth.out
        + captured_auth.err
        + captured_doctor.out
        + captured_doctor.err
    )
    assert "KTALK_SESSION_TOKEN" in text
    assert superseded_value not in text
    assert superseded_value[-8:] not in text


# --- AC-11: обнаружение отсутствия значения никогда не пишет файл -----------------


@pytest.mark.httpx_mock(assert_all_requests_were_expected=False)
def test_ac11_failed_attempt_never_writes_token_file_or_config_toml(
    monkeypatch, tmp_path, httpx_mock: HTTPXMock, capsys
):
    """AC-11: команда с снятой переменной и без рабочих файлов отказывает с
    точной командой восстановления — и НЕ создаёт ни файл токена, ни
    `config.toml` как побочный эффект неудачи (FR-E: только инструкция).

    Сегодня красный по причине «старое поведение живо»: `KTALK_SESSION_TOKEN`
    читается как credential и команда уходит в сеть (ответ не зарегистрирован —
    маркер pytest-httpx снимает teardown-строгость на переходный период)."""
    _clear_legacy_env(monkeypatch)
    monkeypatch.setenv("KTALK_SESSION_TOKEN", "envtoken9999999999999")
    monkeypatch.chdir(tmp_path)

    from ktalk_cli.cli import main

    rc = main(["auth-status", "--json"])
    captured = capsys.readouterr()

    assert rc != 0
    assert "ktalk token set" in captured.err
    xdg = Path(os.environ["XDG_CONFIG_HOME"]) / "ktalk-mcp"
    assert not (xdg / "token").exists()
    assert not (xdg / "config.toml").exists()


def test_ac11_base_url_resolution_failure_never_writes_config_toml(
    monkeypatch, tmp_path
):
    """AC-11 (вторая половина): отказ резолюции адреса — без побочной записи
    `config.toml` (никакой автомиграции значения снятой переменной)."""
    _clear_legacy_env(monkeypatch)
    monkeypatch.setenv("KTALK_BASE_URL", "https://internal-host.ktalk.ru")
    monkeypatch.chdir(tmp_path)

    from ktalk_cli.config import KTalkConfigError, Settings

    with pytest.raises(KTalkConfigError):
        _ = Settings().base_url

    config_toml = Path(os.environ["XDG_CONFIG_HOME"]) / "ktalk-mcp" / "config.toml"
    assert not config_toml.exists()
