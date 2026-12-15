"""ADR-010: резолюция участника встречи через справочник пользователей
(`GET /api/Users` — ADR-029 Д6) — маппер + сетевой вызов вне `client.py` (гейт C13).

Вынесено свободной функцией по тому же приёму, что `rooms.get_room`. Читающая
операция, не мутирует состояние — не оборачивается корреляционной диагностикой
ADR-004 (тот же класс, что `get_room`).

Д6 (FR-5): прежний справочник контактов под PAT отвечает 403 (замер пилота
2026-12-14), живой заменитель — `GET /api/Users` (200). Отката на мёртвый путь
нет; шейп ответа — `{"users": [TalkUser...]}`, поля кандидата маппятся из
`TalkUser` без молчаливого исчезновения: `key` (ключ пользователя для
оркестрации записей, ADR-010), имя (фамилия/имя/отчество), `post`.
"""

from __future__ import annotations

from ktalk_cli.auth import _display_name
from ktalk_cli.client import KTalkClient

_TOP = 25


def _map_candidate(raw: dict) -> dict:
    return {
        "key": raw.get("key"),
        "name": _display_name(raw),
        "post": raw.get("post"),
    }


async def search_contacts(client: KTalkClient, query: str) -> list[dict]:
    """Один GET `/api/Users` -> список кандидатов `{key, name, post}`.

    `top=25`, `fillInMeetingStatus=false`, `includeKiosks=true` — фиксированные
    константы компоновщика запроса (ADR-010-spec §«Интеграционные точки»); у
    `/api/Users` есть одноимённые параметры (PAT-спека), поэтому компоновка
    переезда (Д6) не сужает выдачу молча: `includeKiosks` выставлен явно, а не
    оставлен серверному дефолту, исключающему киоски. Дрейф семантики поиска
    (R4) верифицируется на санкционированной живой пробе до релиза (FR-5 AC4).
    Автовыбора нет: 0/1/>1 совпадений — решение оператора остаётся снаружи
    (см. `formatters.format_search_contacts`).
    """
    profile = client._profile_for("search_contacts")  # noqa: SLF001
    response = await client._client.get(  # noqa: SLF001
        profile.path_template,
        params={
            "query": query,
            "top": _TOP,
            "fillInMeetingStatus": "false",
            "includeKiosks": "true",
        },
    )
    client._classify(response)  # noqa: SLF001
    raw = response.json()
    return [_map_candidate(u) for u in raw.get("users") or []]
