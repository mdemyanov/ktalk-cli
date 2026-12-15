"""AT-design: PAT — единственный режим: ремап search_contacts на `GET /api/Users`
и 429-политика sync — замедление, не падение (ktalk-plugin-6q4, срез S1; ADR-029 Д6, Д8).

Спека: openspec/specs/pat-only-auth/spec.md (Requirements 5, 7). Требование:
docs/20-requirements/2026-12-14-pat-migration.md, FR-5/NFR-1.

Уровень — integration на mock-транспорте `pytest_httpx` (константы NFR-1 — unit;
ADR-029 «Contract with QA-author»). Живые счётчики поиска (фамилия — 2, логин — 1)
и дрейф семантики — ручной уровень при санкции владельца (см. at-design.md).
"""

from __future__ import annotations

import asyncio

import httpx
import pytest
from pytest_httpx import HTTPXMock

# Синтетические фикстуры ФОРМЫ (не боевые значения и не литералы живых запросов).
PAT_DUMMY = "talkusr." + "a" * 38
SEARCH_QUERY = "Фамилия"
BASE_URL = "https://test.ktalk.ru"

_TALK_USERS_SHAPE = {
    "users": [
        {
            "key": "u1",
            "login": "ivanov",
            "surname": "Иванов",
            "firstname": "Иван",
            "patronymic": "Иванович",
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


# --- SC-FR5-3: ни одного запроса к /api/contacts -------------------------------------


def test_fr5_3_search_contacts_profile_targets_api_users():
    """SC-FR5-3 (FR-5 AC3, Д6): профиль `search_contacts` указывает `GET /api/Users`
    (пилот: 200 под PAT); старый путь `/api/contacts` (пилот: 403) не вызывается,
    отката на мёртвый путь нет. Имя команды и контракт вызова сохранены."""
    from ktalk_cli.client import OPERATION_PROFILES

    profile = OPERATION_PROFILES["search_contacts"]
    assert profile is not None
    assert profile.path_template == "/api/Users"


async def test_fr5_3_no_request_reaches_api_contacts_query_param_carried(
    httpx_mock: HTTPXMock, base_url
):
    """SC-FR5-3 (FR-5 AC3, Д6, перехват): вызов search_contacts уходит ровно в
    `/api/Users`, строка поиска — в query-параметре `query`; ни один запрос не
    приходит на `/api/contacts`."""
    httpx_mock.add_response(json=_TALK_USERS_SHAPE)

    from ktalk_cli.client import KTalkClient
    from ktalk_cli.contacts import search_contacts

    async with KTalkClient(base_url=base_url, session_token=PAT_DUMMY) as client:
        results = await search_contacts(client, SEARCH_QUERY)

    assert results, "ремап на живой заменитель обязан приносить результаты"
    request = httpx_mock.get_request()
    assert request.url.path == "/api/Users"
    assert request.url.params.get("query") == SEARCH_QUERY
    assert "/api/contacts" not in str(request.url)


async def test_fr5_4_users_shape_fields_mapped_not_vanished(httpx_mock: HTTPXMock, base_url):
    """SC-FR5-4 (FR-5 AC4, Д6, машинная половина): шейп ответа `{"users":
    [TalkUser...]}` маппится без молчаливого исчезновения полей, которые вывод
    показывал под session: key пользователя (оркестрация записей, ADR-010), имя,
    должность. Сверка полноты на живой пробе — верификация Dev при санкции."""
    httpx_mock.add_response(json=_TALK_USERS_SHAPE)

    from ktalk_cli.client import KTalkClient
    from ktalk_cli.contacts import search_contacts

    async with KTalkClient(base_url=base_url, session_token=PAT_DUMMY) as client:
        results = await search_contacts(client, SEARCH_QUERY)

    assert len(results) == 1
    candidate = results[0]
    assert candidate.get("key") == "u1"
    assert "Иванов" in (candidate.get("name") or "")
    assert candidate.get("post") == "Инженер"


# --- SC-NFR1-2: именованные константы, повторы конечны -------------------------------


def test_nfr1_2_rate_limit_constants_named_finite():
    """SC-NFR1-2 (NFR-1 AC2, Д8): число повторов и база паузы — именованные
    константы `MAX_429_RETRIES` и `BACKOFF_BASE_SECONDS` в `pagination.py`
    (значения из Д8: 5 и 1.2 — арифметика от лимита 60 с / 50 запросов), повторы
    конечны. Поиск через getattr: стаб обязан падать на assert, не на импорт."""
    import ktalk_cli.pagination as pagination

    max_retries = getattr(pagination, "MAX_429_RETRIES", None)
    backoff_base = getattr(pagination, "BACKOFF_BASE_SECONDS", None)
    assert max_retries is not None, (
        "429-политика sync (Д8): MAX_429_RETRIES — именованная константа "
        "в pagination.py, повторы конечны"
    )
    assert backoff_base is not None, (
        "429-политика sync (Д8): BACKOFF_BASE_SECONDS — именованная константа "
        "базы линейной паузы"
    )
    assert max_retries == 5
    assert backoff_base == pytest.approx(1.2)


# --- SC-NFR1-1/3: серия переживает 429 ------------------------------------------------


def _classified_429_error() -> Exception:
    """То, что транспортная классификация обязана поднять на 429: ошибка
    строится `classify_response`, не инстанцируется по имени — стаб не зависит
    от будущего имени класса (оно появляется у Dev и подхватывается здесь)."""
    from ktalk_cli.auth import classify_response

    response = httpx.Response(
        429,
        headers={"Retry-After": "2"},
        request=httpx.Request("GET", f"{BASE_URL}/api/Users"),
    )
    try:
        classify_response(response)
    except Exception as exc:  # noqa: BLE001 - ровно этот объект и есть контракт 429
        return exc
    raise AssertionError("429 обязан классифицироваться ошибкой, не пропускаться")


async def _drive_series(monkeypatch, raw_fetch, *, page_size: int = 2) -> tuple[list, list]:
    """Гоняет страничную серию как конвейер sync (skip_pages + paginate_pages,
    cli_sync._fetch_recordings), записывая паузы через `asyncio.sleep` —
    наблюдаемое «повторяется с паузой»."""
    pauses: list[float] = []

    async def record_sleep(seconds, *args):  # noqa: ANN002 - сигнатура asyncio.sleep
        pauses.append(seconds)

    monkeypatch.setattr(asyncio, "sleep", record_sleep)

    from ktalk_cli.pagination import paginate_pages, skip_pages

    fetch_page = skip_pages(raw_fetch, page_size=page_size, items_key="recordings")
    collected: list[dict] = []
    async for page in paginate_pages(fetch_page):
        collected.extend(page)
    assert pauses, "повтор после 429 обязан идти с паузой (Д8)"
    return collected, pauses


async def test_nfr1_1_429_first_request_retried_with_pause_series_completes(
    monkeypatch, base_url
):
    """SC-NFR1-1 (NFR-1 AC1, Д8, edge ADR-029 «нулевой прогресс до паузы»): 429 на
    ПЕРВОМ же запросе серии — запрос повторяется с паузой, серия доходит до конца,
    не падает. Пауза — база × номер попытки (1.2 на первой попытке)."""
    import ktalk_cli.pagination as pagination

    base = getattr(pagination, "BACKOFF_BASE_SECONDS", None)
    assert base is not None, (
        "429-политика sync (Д8): BACKOFF_BASE_SECONDS — именованная константа базы паузы"
    )
    calls: list[int] = []

    async def raw_fetch(skip: int, top: int) -> dict:
        calls.append(skip)
        if len(calls) == 1:
            raise _classified_429_error()
        items = [{"key": f"rec-{skip + n}"} for n in range(top)] if skip == 0 else []
        return {"recordings": items}

    collected, pauses = await _drive_series(monkeypatch, raw_fetch)

    assert [item["key"] for item in collected] == ["rec-0", "rec-1"]
    assert len(calls) == 3  # 429 + успех + пустая страница-терминатор
    assert pauses[0] == pytest.approx(base)


async def test_nfr1_3_exhausted_retries_name_limit_without_token_value(monkeypatch):
    """SC-NFR1-3 (NFR-1 AC3, Д8): повторов не бесконечно — после исчерпания
    `MAX_429_RETRIES` статус называет 429 и лимит («50 запросов в минуту на
    пользователя») как причину, без значения токена; паузы растут линейно
    (base × попытка: 1.2, 2.4, 3.6, 4.8, 6.0)."""
    import ktalk_cli.pagination as pagination
    from ktalk_cli.auth import KTalkError
    from ktalk_cli.pagination import paginate_pages, skip_pages

    max_retries = getattr(pagination, "MAX_429_RETRIES", None)
    assert max_retries is not None, (
        "429-политика sync (Д8): MAX_429_RETRIES — именованная конечная константа"
    )
    base = getattr(pagination, "BACKOFF_BASE_SECONDS", None)
    assert base is not None, (
        "429-политика sync (Д8): BACKOFF_BASE_SECONDS — именованная константа базы паузы"
    )
    calls: list[int] = []
    pauses: list[float] = []

    async def record_sleep(seconds, *args):  # noqa: ANN002 - сигнатура asyncio.sleep
        pauses.append(seconds)

    monkeypatch.setattr(asyncio, "sleep", record_sleep)

    async def raw_fetch(skip: int, top: int) -> dict:
        calls.append(skip)
        raise _classified_429_error()

    fetch_page = skip_pages(raw_fetch, page_size=2, items_key="recordings")

    async def drive() -> None:
        async for _page in paginate_pages(fetch_page):
            pass

    with pytest.raises(KTalkError) as exc_info:
        await drive()

    message = str(exc_info.value)
    assert len(calls) == 1 + max_retries  # конечность: исходная попытка + повторы
    assert pauses == [pytest.approx(base * attempt) for attempt in range(1, max_retries + 1)]
    assert "429" in message
    assert "50" in message  # лимит из PAT-спеки, не изобретённое число
    assert PAT_DUMMY not in message


async def test_nfr1_1_single_command_429_named_error_exactly_one_request(
    httpx_mock: HTTPXMock, base_url
):
    """Инвариант Д8 (scoped-политика, сторож «ровно один запрос» + красный
    классификацией): разовая команда при 429 НЕ повторяется — получает именованную
    ошибку с атрибутом `status_code == 429` (паттерн ADR-008 §2) после ровно
    одного запроса."""
    import ktalk_cli.auth as auth_module
    from ktalk_cli.auth import KTalkError
    from ktalk_cli.client import KTalkClient

    rate_limit_error = getattr(auth_module, "KTalkRateLimitError", None)
    assert rate_limit_error is not None, (
        "429-политика (Д8): classify_response обязан поднимать именованный "
        "KTalkRateLimitError с атрибутом status_code"
    )
    httpx_mock.add_response(status_code=429)

    async with KTalkClient(base_url=base_url, session_token=PAT_DUMMY) as client:
        with pytest.raises(KTalkError) as exc_info:
            await client.list_recordings(top=1)

    assert isinstance(exc_info.value, rate_limit_error)
    assert getattr(exc_info.value, "status_code", None) == 429
    assert PAT_DUMMY not in str(exc_info.value)
    assert len(httpx_mock.get_requests()) == 1
