"""AT-design: FR-42 — сессионный токен как единственный источник credential.

Покрывает `openspec/specs/talk-api-auth-modes/spec.md`, требование
«Session token is the only credential source» (4 сценария; сценарии 2 и 3 —
"env var wins over file" / "file is the fallback of last resort" — уже покрыты
`tests/test_token_file.py::test_env_session_token_wins_over_file` и
`::test_settings_reads_token_file_when_env_empty` независимо от снятия ключа, не
дублируются здесь). Источник — `content/30-requirements/single-auth-mode.md` FR-42,
issue #10.

Красные по замыслу: сегодня (`config.py`, `auth.py`, `client.py`) `AuthContext.resolve`
и `KTalkClient.__init__` всё ещё отдают приоритет `KTALK_PERSONAL_API_KEY` над
`KTALK_SESSION_TOKEN`, а `Settings.auth_credential` никогда не поднимает исключение
(поднимает только `.auth_mode`, которое ADR-025 снимает). Тесты ниже написаны против
целевого контракта ADR-025 (`auth_credential` — единственная точка отказа) — падают
`AssertionError`/`pytest.raises`-`DID NOT RAISE`, не `ImportError`: используемые имена
(`Settings`, `KTalkClient.from_settings`, `KTalkConfigError`) уже существуют сегодня.
"""

from __future__ import annotations

import pytest
from pytest_httpx import HTTPXMock


@pytest.fixture
def base_url():
    return "https://test.ktalk.ru"


def test_fr42_1_personal_key_alone_raises_same_config_error_as_empty_env(
    monkeypatch, tmp_path
):
    """Spec Scenario «No session credential anywhere is a configuration error...»:
    ключ задан один, сессии и файла нет -> тот же отказ конфигурации, что и при
    полностью пустом окружении (не «работает под ключом», как сегодня).

    ADR-027: изоляция от файла токена больше не нужна переменной
    `KTALK_TOKEN_FILE` (снята) — conftest изолирует `XDG_CONFIG_HOME`, файла
    нет по построению."""
    monkeypatch.setenv("KTALK_PERSONAL_API_KEY", "pk-legacy-0001")
    monkeypatch.delenv("KTALK_SESSION_TOKEN", raising=False)
    monkeypatch.chdir(tmp_path)

    from ktalk_cli.config import KTalkConfigError, Settings

    with pytest.raises(KTalkConfigError):
        _ = Settings().auth_credential


def test_fr42_2_personal_key_alone_error_names_key_only_as_superseded(
    monkeypatch, tmp_path
):
    """Spec Scenario «No session credential anywhere...» в редакции ADR-027
    (FR-D): текст ошибки называет команду восстановления `ktalk token set`;
    снятая переменная называется ТОЛЬКО как заданная, но больше не читаемая
    (уведомление `_with_legacy_notice`), не как способ починить — её значение
    в текст не попадает ни в каком виде."""
    monkeypatch.setenv("KTALK_PERSONAL_API_KEY", "pk-legacy-0001")
    monkeypatch.delenv("KTALK_SESSION_TOKEN", raising=False)
    monkeypatch.chdir(tmp_path)

    from ktalk_cli.config import KTalkConfigError, Settings

    with pytest.raises(KTalkConfigError) as exc_info:
        _ = Settings().auth_credential

    message = str(exc_info.value)
    assert "ktalk token set" in message
    assert "KTALK_PERSONAL_API_KEY" in message
    assert "больше не читаются" in message
    assert "pk-legacy-0001" not in message


async def test_fr42_3_both_set_request_carries_session_value_not_header_or_key(
    monkeypatch, httpx_mock: HTTPXMock, base_url, file_config
):
    """Spec Scenario «Only the file token resolves, regardless of the legacy
    variable» на файловом контуре (ADR-027), транспорт — ADR-029 Д3 (FR-2):
    файл токена и снятая переменная заданы одновременно -> запрос несёт
    заголовок `X-Auth-Token` со значением ФАЙЛА, не несёт query-параметра с
    секретом, значение ключа нигде не встречается (заголовки/URL).
    """
    monkeypatch.setenv("KTALK_PERSONAL_API_KEY", "pk-legacy-0002")
    httpx_mock.add_response(json={"recordings": []})

    from ktalk_cli.client import KTalkClient
    from ktalk_cli.config import Settings

    async with KTalkClient.from_settings(Settings()) as client:
        await client.list_recordings()

    request = httpx_mock.get_request()
    # FR-2/Д3: раньше здесь проверялся query `sessionToken=...` — транспорт
    # переехал на заголовок, единственный источник значения остался файл.
    assert request.headers.get("X-Auth-Token") == "talkusr.FILEtoken00000000001a"
    assert "sessionToken" not in str(request.url)
    assert "pk-legacy-0002" not in str(request.url)
    assert "pk-legacy-0002" not in str(request.headers)


def test_fr42_4_neither_set_error_names_set_command_not_legacy_variable(
    monkeypatch, tmp_path
):
    """Spec Scenario «No session credential anywhere...», ветка «ничего не
    задано» (регрессия по форме сообщения) в редакции ADR-027 (FR-E): сообщение
    называет команду `ktalk token set -` как единственный путь восстановления;
    без заданных снятых переменных уведомления нет — имя `KTALK_*` в тексте не
    появляется (переменная больше не предлагается как способ починить)."""
    monkeypatch.delenv("KTALK_PERSONAL_API_KEY", raising=False)
    monkeypatch.delenv("KTALK_SESSION_TOKEN", raising=False)
    monkeypatch.chdir(tmp_path)

    from ktalk_cli.config import KTalkConfigError, Settings

    with pytest.raises(KTalkConfigError) as exc_info:
        _ = Settings().auth_credential

    message = str(exc_info.value)
    assert "ktalk token set" in message
    assert "KTALK_PERSONAL_API_KEY" not in message
    assert "KTALK_SESSION_TOKEN" not in message
