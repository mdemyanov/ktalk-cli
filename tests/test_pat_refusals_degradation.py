"""AT-design: PAT — единственный режим: управляемый отказ семейства
conferencesHistory до сети, явная деградация участников с `incomplete`,
секрет-барьер на отказных путях (ktalk-plugin-6q4, срез S1; ADR-029 Д5, Д7, Д10).

Спека: openspec/specs/pat-only-auth/spec.md (Requirements 4, 6, 9). Требование:
docs/20-requirements/2026-12-14-pat-migration.md, FR-4/FR-6/NFR-3.

Уровень — integration на mock-транспорте (отказы Д5 — мок БЕЗ маршрутов: сеть не
трогается, ноль HTTP-вызовов); ADR-029 «Contract with QA-author».
"""

from __future__ import annotations

import httpx
import pytest
from pytest_httpx import HTTPXMock

# Синтетические фикстуры ФОРМЫ (не боевые значения).
PAT_DUMMY = "talkusr." + "a" * 38
SESSION_FORM_DUMMY = "retiredsessiontoken00000000001a"
NO_FORM_VALUE = "abc def 123456789012345"
BASE_URL = "https://test.ktalk.ru"

_RECORDING_DETAIL = {
    "key": "rec-1",
    "conferenceKey": "conf-1",
    "participantsCount": 5,
    "participants": [
        {"userInfo": {"key": "u1", "login": "u1", "surname": "Иванов", "firstname": "И"}},
        {"userInfo": {"key": "u2", "login": "u2", "surname": "Петров", "firstname": "П"}},
    ],
}

_TALK_USER_SHAPE = {
    "users": [
        {
            "key": "u1",
            "login": "ivanov",
            "surname": "Иванов",
            "firstname": "Иван",
            "post": "Инженер",
            "department": "Отдел разработки",
            "hasEmail": True,
            "hasMobilePhone": True,
            "hasInnerPhone": False,
            "roles": [{"name": "Участник"}],
            "avatarUrl": "/avatars/u1.png",
        }
    ]
}


@pytest.fixture
def base_url():
    return BASE_URL


# --- SC-FR4-1: профили семейства conferencesHistory сняты до сети --------------------


def test_fr4_1_conference_and_chat_profiles_are_none_with_human_labels():
    """SC-FR4-1 (FR-4 AC1, Д5): `get_conference` и `get_chat_messages` не имеют
    рабочего пути под PAT (`OPERATION_PROFILES[...] is None` — прецедент
    `list_archive`), и обе операции названы человечьими словами в
    `OPERATION_LABELS` — текст отказа говорит словами, не идентификатором кода."""
    from ktalk_cli.client import OPERATION_LABELS, OPERATION_PROFILES

    assert OPERATION_PROFILES["get_conference"] is None
    assert OPERATION_PROFILES["get_chat_messages"] is None
    assert OPERATION_LABELS["get_conference"]
    assert OPERATION_LABELS["get_chat_messages"]


async def test_fr4_1_conference_refusal_names_operation_and_remains_before_network(
    httpx_mock: HTTPXMock, base_url
):
    """SC-FR4-1 (FR-4 AC1, Д5): прямой вызов get_conference под PAT — управляемый
    отказ ДО сети (мок без маршрутов: ноль HTTP-вызовов); текст называет операцию,
    её недоступность под PAT и что остаётся доступным (данные записи через
    get_recording); сырой 403 не доходит до потребителя."""
    from ktalk_cli.client import KTalkClient, OperationNotAvailableError

    async with KTalkClient(base_url=base_url, session_token=PAT_DUMMY) as client:
        with pytest.raises(OperationNotAvailableError) as exc_info:
            await client.get_conference("conf-1")

    message = str(exc_info.value)
    assert "етализация конференции" in message  # человечья подпись операции (Д5)
    assert "PAT" in message
    assert "recording" in message.lower() or "запис" in message.lower()
    assert PAT_DUMMY not in message
    assert httpx_mock.get_requests() == []


async def test_fr4_2_chat_messages_refusal_before_any_subrequest_without_token_value(
    httpx_mock: HTTPXMock, base_url
):
    """SC-FR4-2 (FR-4 AC2, Д5): операции chat-сообщений отказывают управляемо на
    ВХОДЕ оркестрации — раньше любых подзапросов (мок без маршрутов: ни
    get_recording, ни сам чат не доходят до сети); значение токена в сообщении
    отсутствует."""
    from ktalk_cli.client import KTalkClient, OperationNotAvailableError

    async with KTalkClient(base_url=base_url, session_token=PAT_DUMMY) as client:
        with pytest.raises(OperationNotAvailableError) as exc_info:
            await client.get_chat_messages(recording_key="rec-1")

    assert "общения чата" in str(exc_info.value)  # человечья подпись операции (Д5)
    assert PAT_DUMMY not in str(exc_info.value)
    assert httpx_mock.get_requests() == []


# --- SC-FR6-1/2: явная деградация участников -----------------------------------------


@pytest.mark.httpx_mock(assert_all_responses_were_requested=False)
async def test_fr6_1_conference_source_unavailable_returns_recording_participants_incomplete_true(
    httpx_mock: HTTPXMock, base_url
):
    """SC-FR6-1 + SC-FR4-1 «внутри оркестрации» (FR-6 AC1, Д7): недоступный
    conference-источник (пилот: 403 семейства conferencesHistory) оркестрация
    полного состава переживает — участники recording-источника, `incomplete=true`,
    статус НЕ ошибка; перехватывается только управляемый отказ конференции."""
    httpx_mock.add_response(json=_RECORDING_DETAIL)
    # Ответ 403 — задокументированный замер пилота для пути conferencesHistory;
    # сам запрос под Д5 не уходит (управляемый отказ до сети), ответ остаётся
    # незапрошенным — потому assert_all_responses_were_requested=False выше.
    httpx_mock.add_response(status_code=403)  # путь conferencesHistory под PAT

    from ktalk_cli.client import KTalkClient

    async with KTalkClient(base_url=base_url, session_token=PAT_DUMMY) as client:
        result = await client.get_full_participants("rec-1")

    assert result["incomplete"] is True
    keys = {p.get("ktalk_id") for p in result["participants"]}
    assert keys == {"u1", "u2"}


@pytest.mark.httpx_mock(assert_all_responses_were_requested=False)
async def test_fr6_1_recording_source_covering_count_reports_incomplete_false(
    httpx_mock: HTTPXMock, base_url
):
    """SC-FR6-2 (FR-6 AC2, Д7): recording-источник, покрывающий
    `participantsCount`, даёт `incomplete=false` даже при отказанном
    conference-источнике — счётчик честен в обе стороны."""
    detail = dict(_RECORDING_DETAIL)
    detail["participantsCount"] = 2
    httpx_mock.add_response(json=detail)
    httpx_mock.add_response(status_code=403)  # незапрошенный: отказ Д5 до сети

    from ktalk_cli.client import KTalkClient

    async with KTalkClient(base_url=base_url, session_token=PAT_DUMMY) as client:
        result = await client.get_full_participants("rec-1")

    assert result["incomplete"] is False


@pytest.mark.httpx_mock(assert_all_responses_were_requested=False)
async def test_fr6_2_merge_semantics_count_absent_or_zero_incomplete_false(
    httpx_mock: HTTPXMock, base_url
):
    """SC-FR6-2 (FR-6 AC2, edge ADR-029; сторож — зелёный с рождения, Д7):
    поле `participantsCount` отсутствует или равно 0 при пустом recording-списке —
    `incomplete=false`, не ошибка."""
    detail_no_count = {"key": "rec-1", "conferenceKey": "conf-1", "participants": []}
    httpx_mock.add_response(json=detail_no_count)
    # Ответы конференции ниже — задокументированная форма Д7; сам запрос под Д5
    # не уходит (отказ до сети), ответы остаются незапрошенными — потому
    # assert_all_responses_were_requested=False выше.
    httpx_mock.add_response(json={"artifacts": {"participants": []}})

    detail_zero = {"key": "rec-1", "conferenceKey": "conf-1", "participantsCount": 0}
    httpx_mock.add_response(json=detail_zero)
    httpx_mock.add_response(json={"artifacts": {"participants": []}})

    from ktalk_cli.client import KTalkClient

    async with KTalkClient(base_url=base_url, session_token=PAT_DUMMY) as client:
        assert (await client.get_full_participants("rec-1"))["incomplete"] is False
        assert (await client.get_full_participants("rec-1"))["incomplete"] is False


async def test_fr6_1_only_managed_refusal_is_caught_network_error_surfaces(
    httpx_mock: HTTPXMock, base_url
):
    """Инвариант Д7 (сторож — зелёный с рождения): оркестрация перехватывает
    ТОЛЬКО управляемый отказ конференции; сетевые отказы всплывают, не глотаются
    и не маскируются под частичный результат.

    Адаптация механизма под Д5 ADR-029 (утверждение не ослаблено): под Д5
    `get_conference` отказывает ДО сети (`OperationNotAvailableError` — ровно
    тот перехватываемый класс), и сетевой отказ внутри оркестрации остаётся
    возможным только на `get_recording` — 500 гонится туда."""
    httpx_mock.add_response(status_code=500)  # сеть падает на get_recording

    from ktalk_cli.auth import KTalkError
    from ktalk_cli.client import KTalkClient

    async with KTalkClient(base_url=base_url, session_token=PAT_DUMMY) as client:
        with pytest.raises(KTalkError):
            await client.get_full_participants("rec-1")

    assert httpx_mock.get_requests(), "сетевой отказ обязан дойти до провода"


# --- SC-NFR3-1: секрет не появляется ни на одном отказном пути -----------------------


async def test_nfr3_1_refusal_paths_leak_no_dummy_value(httpx_mock: HTTPXMock):
    """SC-NFR3-1 (NFR-3 AC1, Д10): фиктивные значения в файле/клиенте — ни
    валидатор формы, ни классификация 401/403/429, ни управляемый отказ, ни repr
    клиента/контекста не печатают значение."""
    from ktalk_cli.auth import (
        AuthContext,
        OperationNotAvailableError,
        classify_response,
    )
    from ktalk_cli.client import KTalkClient
    from ktalk_cli.token_file import token_path, write_token

    leaking: list[str] = []

    # 1) отказ валидатора формы (обеими формами фиктивных значений)
    for value in (NO_FORM_VALUE, PAT_DUMMY):
        try:
            write_token(value)
        except ValueError as exc:
            if value in str(exc):
                leaking.append(f"write_token({value[:9]}…)")
    token_path().unlink(missing_ok=True)

    # 2) классификация транспортных отказов
    for status in (401, 403, 429):
        response = httpx.Response(status, request=httpx.Request("GET", f"{BASE_URL}/x"))
        try:
            classify_response(response)
        except Exception as exc:  # noqa: BLE001 - предмет теста: текст отказа
            for value in (PAT_DUMMY, SESSION_FORM_DUMMY):
                if value in str(exc):
                    leaking.append(f"classify_response({status}) несёт значение")

    # 3) repr не несёт значения
    if PAT_DUMMY in repr(AuthContext(credential=PAT_DUMMY)):
        leaking.append("repr(AuthContext) несёт значение")

    # 4) управляемый отказ конференции (Д5): должен существовать и молчать
    async with KTalkClient(base_url=BASE_URL, session_token=PAT_DUMMY) as client:
        try:
            await client.get_conference("conf-1")
        except OperationNotAvailableError as exc:
            if PAT_DUMMY in str(exc):
                leaking.append("get_conference: управляемый отказ несёт значение")
        except Exception:  # noqa: BLE001 - любой исход, кроме управляемого отказа
            leaking.append("get_conference: нет управляемого отказа до сети (Д5)")

    assert httpx_mock.get_requests() == []
    assert leaking == [], (
        "значение креденшела попало в отказные пути (NFR-3): " + "; ".join(leaking)
    )
