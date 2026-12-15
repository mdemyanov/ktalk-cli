"""AT-design: PAT — единственный режим: транспорт `X-Auth-Token`, снятие query
`sessionToken`, проба живости `GET /api/Users/profile` (ktalk-plugin-6q4, срез S1;
ADR-029 Д3, Д9).

Спека: openspec/specs/pat-only-auth/spec.md (Requirements 2, 8). Требование:
docs/20-requirements/2026-12-14-pat-migration.md, FR-2/NFR-2.

Уровень — integration на mock-транспорте `pytest_httpx` (ADR-029 «Contract with
QA-author»: группы Д3/Д9); сеть не вызывается, живые пробы 206/403 — ручной
уровень при санкции владельца (см. at-design.md).
"""

from __future__ import annotations

import httpx
import pytest
from pytest_httpx import HTTPXMock

# Синтетическая фикстура ФОРМЫ PAT (не боевой ключ): 8 префикс + 32 хвост = 40.
PAT_DUMMY = "talkusr." + "a" * 38

BASE_URL = "https://test.ktalk.ru"


@pytest.fixture
def base_url():
    return BASE_URL


@pytest.fixture
def pat_client(base_url):
    from ktalk_cli.client import KTalkClient

    client = KTalkClient(base_url=base_url, session_token=PAT_DUMMY)
    yield client
    # httpx-клиент закрывается в асинхронном тесте; синхронные тесты этого файла
    # транспорт не трогают.


# --- SC-FR2-1: заголовок на каждом запросе, query без sessionToken -------------------


async def test_fr2_1_every_request_carries_x_auth_token_and_no_sessiontoken_query(
    httpx_mock: HTTPXMock, base_url, pat_client
):
    """SC-FR2-1 (FR-2 AC1, Д3): любой запрос несёт заголовок `X-Auth-Token` со
    значением ЦЕЛИКОМ (префикс `talkusr.` входит) и не несёт `sessionToken`
    в query — секрет уходит из URL и серверных логов."""
    httpx_mock.add_response(json={"recordings": []})

    async with pat_client:
        await pat_client.list_recordings(top=1)

    request = httpx_mock.get_request()
    assert request.headers.get("X-Auth-Token") == PAT_DUMMY
    assert "sessionToken" not in str(request.url)
    assert "sessionToken" not in request.url.params


async def test_fr2_1_download_stream_relative_url_resolves_from_base_url_with_header(
    httpx_mock: HTTPXMock, base_url, pat_client
):
    """SC-FR2-1 + машинная половина SC-FR2-2 (FR-2 AC1/AC2, Д3): относительный
    `qualities[].fileUrl` резолвится от base_url, потоковый запрос несёт тот же
    заголовок и не несёт `sessionToken`. Живая половина (206/403 на стенде) —
    ручной уровень при санкции владельца."""
    httpx_mock.add_response(status_code=206, text="media-bytes")

    async with pat_client:
        async with pat_client.stream("GET", "/media/qualities/original.mp4") as response:
            assert response.status_code == 206
            body = (await response.aread()).decode("utf-8")

    assert body == "media-bytes"
    request = httpx_mock.get_request()
    assert str(request.url).startswith(BASE_URL)
    assert request.url.path == "/media/qualities/original.mp4"
    assert request.headers.get("X-Auth-Token") == PAT_DUMMY
    assert "sessionToken" not in str(request.url)


# --- SC-NFR2-1: проба живости — GET /api/Users/profile -------------------------------


async def test_nfr2_1_liveness_probe_targets_users_profile(
    httpx_mock: HTTPXMock, base_url, pat_client
):
    """SC-NFR2-1 (NFR-2 AC1, Д9): проба живости `get_auth_status` выполняется
    `GET /api/Users/profile` (PAT-спека: профиль текущего пользователя и срок
    его сессии), не списком записей."""
    httpx_mock.add_response(json={"login": "probe-user", "sessionExpiresAt": None})

    async with pat_client:
        status = await pat_client.get_auth_status()

    assert status.alive is True
    assert httpx_mock.get_request().url.path == "/api/Users/profile"


async def test_nfr2_1_probe_without_token_file_refuses_config_before_network(httpx_mock):
    """SC-NFR2-1 (edge ADR-029, сторож — зелёный с рождения): файла токена нет —
    отказ конфигурации до сети; ни одного HTTP-вызова проба не делает."""
    from ktalk_cli.client import KTalkClient
    from ktalk_cli.config import KTalkConfigError, Settings

    with pytest.raises(KTalkConfigError):
        async with KTalkClient.from_settings(Settings()) as client:
            await client.get_auth_status()

    assert httpx_mock.get_requests() == []


# --- SC-NFR2-2: 401 — истёк/отозван, ровно один путь починки ------------------------


async def test_nfr2_2_probe_401_diagnosis_names_expiry_and_single_fix_path(
    httpx_mock: HTTPXMock, base_url, pat_client
):
    """SC-NFR2-2 (NFR-2 AC2, Д9): 401 на пробе — диагноз «истёк или отозван» и
    ровно один путь починки (Настройки Толка → API ключи → Выпустить ключ,
    старый отозвать); значение токена в диагнозе отсутствует."""
    httpx_mock.add_response(status_code=401)

    async with pat_client:
        status = await pat_client.get_auth_status()

    note = status.note or ""
    assert status.alive is False
    assert "истёк" in note.lower() or "отозван" in note.lower()
    assert "ыпустить" in note  # «Выпустить ключ» — единственный названный путь починки
    assert PAT_DUMMY not in note


def test_nfr2_2_classify_401_text_names_pat_issuance_not_session():
    """SC-NFR2-2 (Д1/Д9: тексты 401 PAT-нейтральны): классификация 401 называет
    истечение/отзыв и путь выпуска нового ключа, не «токен сессии» — session
    как режим снят целиком, и тексты об этом не врут."""
    from ktalk_cli.auth import KTalkAuthError, classify_response

    response = httpx.Response(401, request=httpx.Request("GET", f"{BASE_URL}/api/Users/profile"))
    with pytest.raises(KTalkAuthError) as exc_info:
        classify_response(response)
    message = str(exc_info.value)
    assert "сесси" not in message.lower()
    assert "истёк" in message.lower() or "отозван" in message.lower()
    assert "ыпустить" in message


# --- SC-NFR2-3: 403 — не повод объявлять токен мёртвым -------------------------------


async def test_nfr2_3_probe_403_reports_alive_with_rights_note(
    httpx_mock: HTTPXMock, base_url, pat_client
):
    """SC-NFR2-3 (NFR-2 AC3, Д9): 403 на пробе — токен жив (`alive=true`),
    диагноз называет нехватку прав на ПРОБНУЮ операцию; разведение 401/403
    сохраняется (ADR-025), проба при этом идёт в `/api/Users/profile`."""
    httpx_mock.add_response(status_code=403)

    async with pat_client:
        status = await pat_client.get_auth_status()

    assert httpx_mock.get_request().url.path == "/api/Users/profile"
    assert status.alive is True
    note = status.note or ""
    assert "прав" in note.lower()
    assert PAT_DUMMY not in note


# --- SC-NFR2-4: sessionExpiresAt: null — названо, не замазано ------------------------


async def test_nfr2_4_null_sessionexpiresat_honest_note_no_remaining_term(
    httpx_mock: HTTPXMock, base_url, pat_client
):
    """SC-NFR2-4 (NFR-2 AC4, Д9, машинная половина): PAT-профиль отвечает
    `sessionExpiresAt: null` — диагностика не показывает «оставшийся срок» и
    прямо говорит, что срок из API не читается (ручная проверка полного текста —
    в at-design.md). Форма AuthStatus не расширяется: факты — в `note`."""
    httpx_mock.add_response(json={"login": "probe-user", "sessionExpiresAt": None})

    async with pat_client:
        status = await pat_client.get_auth_status()

    assert httpx_mock.get_request().url.path == "/api/Users/profile"
    note = status.note or ""
    assert "остал" not in note.lower()
    assert "не читается" in note.lower()
    assert PAT_DUMMY not in note
