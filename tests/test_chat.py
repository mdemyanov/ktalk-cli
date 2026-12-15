"""AT-design: чат встречи (FR-10) — ADR-029 Д5 (FR-4).

Под PAT семейство `/api/conferencesHistory` недоступно (замер пилота
2026-12-14: 403): `get_chat_messages` отказывает управляемо на ВХОДЕ
оркестрации, до любых подзапросов, и ручная сборка пути `.../chat/messages`
удалена как мёртвый код (Д5). Прежние сценарии этого файла (резолв канала по
детали встречи, резолв conferenceKey по recording_key, 403 конкретного канала)
исполняли оркестрацию, которой под PAT не существует, — адаптированы на её
входной отказ; класс отказа/ноль HTTP-вызовов не weakened, каждый сценарий
сохранён как проверка одного и того же контракта Д5 с разных входов.
"""

from __future__ import annotations

import pytest
from pytest_httpx import HTTPXMock


@pytest.fixture
def base_url():
    return "https://test.ktalk.ru"


async def test_ac_fr10_2_missing_channel_resolves_available_channels_first(
    httpx_mock: HTTPXMock, base_url
):
    """AC FR-10/2 (адаптация под Д5): канал не указан явно — раньше клиент
    резолвил доступные каналы из деталей встречи; под PAT отказ приходит
    на входе оркестрации чата, до резолва канала и любых подзапросов."""
    from ktalk_cli.client import KTalkClient, OperationNotAvailableError

    async with KTalkClient(base_url=base_url, session_token="sess-1") as client:
        with pytest.raises(OperationNotAvailableError) as exc_info:
            await client.get_chat_messages(conference_key="CONF-1")

    assert "общения чата" in str(exc_info.value)
    assert httpx_mock.get_requests() == []


async def test_get_chat_messages_resolves_conference_key_from_recording_key(
    httpx_mock: HTTPXMock, base_url
):
    """Оркестрация из client-modules-spec (адаптация под Д5): recording_key ->
    резолв conferenceKey -> резолв канала -> сообщения. Под PAT оркестрация не
    начинается: отказ на входе, запись (`get_recording`) не запрашивается."""
    from ktalk_cli.client import KTalkClient, OperationNotAvailableError

    async with KTalkClient(base_url=base_url, session_token="sess-1") as client:
        with pytest.raises(OperationNotAvailableError):
            await client.get_chat_messages(recording_key="REC-1")

    assert httpx_mock.get_requests() == []


async def test_ac_fr10_4_forbidden_channel_gives_readable_permission_message(
    httpx_mock: HTTPXMock, base_url
):
    """AC FR-10/4 (адаптация под Д5): 403 конкретного канала больше не достижим
    — чат-сообщения отказывают до сети с человечьим названием операции; значение
    токена в тексте отказа отсутствует."""
    from ktalk_cli.client import KTalkClient, OperationNotAvailableError

    async with KTalkClient(base_url=base_url, session_token="sess-1") as client:
        with pytest.raises(OperationNotAvailableError) as exc_info:
            await client.get_chat_messages(conference_key="CONF-1", channel="vip")

    text = str(exc_info.value)
    assert "прав" in text.lower() or "недоступна" in text.lower()
    assert "sess-1" not in text
    assert httpx_mock.get_requests() == []
