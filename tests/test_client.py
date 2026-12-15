import pytest
from pytest_httpx import HTTPXMock


@pytest.fixture
def base_url():
    return "https://test.ktalk.ru"


@pytest.fixture
def session_token():
    return "test-session-token"


async def test_list_recordings(httpx_mock: HTTPXMock, base_url, session_token):
    response_data = {"recordings": []}
    httpx_mock.add_response(json=response_data)

    from ktalk_cli.client import KTalkClient

    async with KTalkClient(base_url=base_url, session_token=session_token) as client:
        result = await client.list_recordings(top=30, order_mode="byTimeNewFirst")

    assert result == response_data
    request = httpx_mock.get_request()
    # ADR-029 Д3 (FR-2): credential — заголовок X-Auth-Token, query-параметра
    # с секретом нет (адаптация: раньше здесь проверялся `sessionToken=...`).
    assert request.headers.get("X-Auth-Token") == session_token
    assert "sessionToken" not in str(request.url)
    assert "/api/recordings?" in str(request.url)


async def test_list_recordings_with_filters(httpx_mock: HTTPXMock, base_url, session_token):
    response_data = {"recordings": []}
    httpx_mock.add_response(json=response_data)

    from ktalk_cli.client import KTalkClient

    async with KTalkClient(base_url=base_url, session_token=session_token) as client:
        result = await client.list_recordings(
            query="standup",
            start_from="2026-03-01T00:00:00",
            start_to="2026-04-01T00:00:00",
            top=10,
        )

    assert result == response_data
    request = httpx_mock.get_request()
    assert "query=standup" in str(request.url)
    assert "startFrom=2026-03-01" in str(request.url)


async def test_get_recording(httpx_mock: HTTPXMock, base_url, session_token):
    response_data = {"id": "rec-123", "title": "Test Recording"}
    httpx_mock.add_response(json=response_data)

    from ktalk_cli.client import KTalkClient

    async with KTalkClient(base_url=base_url, session_token=session_token) as client:
        result = await client.get_recording("rec-123")

    assert result == response_data
    request = httpx_mock.get_request()
    assert "/api/recordings/rec-123" in str(request.url)


async def test_get_transcript(httpx_mock: HTTPXMock, base_url, session_token):
    response_data = {"status": "complete", "tracks": []}
    httpx_mock.add_response(json=response_data)

    from ktalk_cli.client import KTalkClient

    async with KTalkClient(base_url=base_url, session_token=session_token) as client:
        result = await client.get_transcript("rec-123")

    assert result == response_data
    request = httpx_mock.get_request()
    assert "/api/recordings/rec-123/transcript" in str(request.url)


async def test_get_summary(httpx_mock: HTTPXMock, base_url, session_token):
    response_data = {
        "shortSummaryV2": {"status": "success", "chunks": []},
        "protocolV2": {"status": "success", "chunks": []},
        "transcriptionV2": {"status": "success", "tracks": []},
    }
    httpx_mock.add_response(json=response_data)

    from ktalk_cli.client import KTalkClient

    async with KTalkClient(base_url=base_url, session_token=session_token) as client:
        result = await client.get_summary("rec-123")

    assert result == response_data
    request = httpx_mock.get_request()
    assert "/api/recordings/v2/rec-123/summary" in str(request.url)


async def test_get_summary_by_type(httpx_mock: HTTPXMock, base_url, session_token):
    response_data = {"status": "success", "chunks": []}
    httpx_mock.add_response(json=response_data)

    from ktalk_cli.client import KTalkClient

    async with KTalkClient(base_url=base_url, session_token=session_token) as client:
        result = await client.get_summary_by_type("rec-123", "shortSummary")

    assert result == response_data
    request = httpx_mock.get_request()
    assert "/api/recordings/rec-123/summary/shortSummary" in str(request.url)


async def test_error_401(httpx_mock: HTTPXMock, base_url, session_token):
    httpx_mock.add_response(status_code=401, text="Unauthorized")

    from ktalk_cli.client import KTalkAuthError, KTalkClient

    # ADR-029 Д1/Д9: текст 401 PAT-нейтрален — «истёк или отозван» и путь
    # выпуска нового ключа (адаптация: раньше матч был «Токен сессии истёк»).
    async with KTalkClient(base_url=base_url, session_token=session_token) as client:
        with pytest.raises(KTalkAuthError, match="истёк"):
            await client.list_recordings()


async def test_error_403(httpx_mock: HTTPXMock, base_url, session_token):
    """403 в session-режиме — это нехватка прав, а не истёкший токен (ADR-003).

    Контракт изменён осознанно: раньше 401 и 403 давали одно сообщение, и при
    отказе по правам пользователю советовали обновить рабочий токен.
    """
    httpx_mock.add_response(status_code=403, text="Forbidden")

    from ktalk_cli.client import KTalkAuthError, KTalkClient

    async with KTalkClient(base_url=base_url, session_token=session_token) as client:
        with pytest.raises(KTalkAuthError, match="Доступ запрещён") as exc:
            await client.list_recordings()
    assert "истёк" not in str(exc.value), "403 не должен советовать обновлять токен"


async def test_error_404(httpx_mock: HTTPXMock, base_url, session_token):
    httpx_mock.add_response(status_code=404, text="Not Found")

    from ktalk_cli.client import KTalkClient, KTalkNotFoundError

    async with KTalkClient(base_url=base_url, session_token=session_token) as client:
        with pytest.raises(KTalkNotFoundError, match="не найден"):
            await client.get_recording("bad-key")


async def test_get_recording_quotes_path_traversal_in_key(
    httpx_mock: HTTPXMock, base_url, session_token
):
    """Security review SEC-001: `recording_key` подставлялся в `path_template.format(...)`
    без квотирования — "../" в значении меняло фактический путь запроса на проводе
    (например, "../admin" без квотирования отправило бы буквальный
    `/api/recordings/../admin`, который схлопывается в `/api/admin` до диспетчеризации
    `OPERATION_PROFILES`, ради которой ADR-003 и вводил профиль). `raw_path` — то, что
    реально уходит на сервер (в отличие от декодирующего удобного `.path`)."""
    httpx_mock.add_response(json={"id": "n/a"})

    from ktalk_cli.client import KTalkClient

    async with KTalkClient(base_url=base_url, session_token=session_token) as client:
        await client.get_recording("../admin")

    request = httpx_mock.get_request()
    # ADR-029 Д3: query-параметра с секретом нет — raw_path без query-хвоста.
    assert request.url.raw_path == b"/api/recordings/..%2Fadmin"
    assert request.headers.get("X-Auth-Token") == session_token


async def test_get_chat_messages_refuses_before_network_under_pat(
    httpx_mock: HTTPXMock, base_url, session_token
):
    """ADR-029 Д5 (FR-4, адаптация): под PAT семейство conferencesHistory
    недоступно — `get_chat_messages` отказывает управляемо на входе оркестрации,
    до любых подзапросов; ручная сборка пути `.../chat/messages` (и с ней предмет
    прежнего SEC-001 теста квотирования) удалена как мёртвый код."""
    from ktalk_cli.client import KTalkClient, OperationNotAvailableError

    async with KTalkClient(base_url=base_url, session_token=session_token) as client:
        with pytest.raises(OperationNotAvailableError) as exc_info:
            await client.get_chat_messages(conference_key="../secret", channel="general")

    assert "общения чата" in str(exc_info.value)
    assert httpx_mock.get_requests() == []
