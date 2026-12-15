"""Таблица «операция -> путь» (FR-6) + примитивы подстановки в путь. Вынесено из
`auth.py` (гейт C13 — самая длинная top-level декларация модуля превысила порог
при росте таблицы ADR-010/ADR-011).

ADR-025: таблица схлопнута из «операция -> режим -> профиль|None» в «операция ->
профиль|None» — единственный режим авторизации не с чем сравнивать, второе
измерение убрано, не сужено до одного значения. ADR-029: значения путей — под PAT
(заголовок `X-Auth-Token`); операции без PAT-поверхности (`None`) отказывают
управляемо до сети, ремапы названы в месте записи.

`auth.py` реэкспортирует эти имена — расположение импорта не влияет на
видимость атрибута модуля, тот же приём, что `client.py` уже применяет к
`auth.py`.
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import quote

OPERATION_LABELS = {
    "list_archive": "архив",
    "get_conference": "детализация конференции",
    "get_chat_messages": "сообщения чата",
    "get_room": "чтение комнаты",
    "get_calendar": "чтение календаря",
    "create_meeting": "создание встречи",
    "search_contacts": "поиск контактов",
    "cancel_meeting": "отмена встречи",
}


def quote_path_param(value: object) -> str:
    """SEC-001: квотирует значение перед подстановкой в `path_template.format(...)` —
    без этого "../" в recording_key/conference_key меняет фактический путь запроса
    (например, "../admin" схлопывает /api/recordings/../admin в /api/admin)."""
    return quote(str(value), safe="")


@dataclass(frozen=True)
class EndpointProfile:
    """Путь одной операции (ADR-025: `required_scope` снят — scope был понятием
    режима ключа; ADR-029: PAT не вводит понятия scope)."""

    path_template: str
    mutating: bool = False  # ADR-008/ADR-029 Д4: признак мутирующей операции


# Таблица «операция -> путь» (FR-6, схлопнута ADR-025; пути под PAT — ADR-029 Д4).
# Отсутствие записи или значение None — управляемый отказ до сети, не голый 401/403.
OPERATION_PROFILES: dict[str, EndpointProfile | None] = {
    "list_recordings": EndpointProfile("/api/recordings"),
    "get_recording": EndpointProfile("/api/recordings/{key}"),
    "get_transcript": EndpointProfile("/api/recordings/{key}/transcript"),
    "get_summary": EndpointProfile("/api/recordings/v2/{key}/summary"),
    "get_summary_by_type": EndpointProfile("/api/recordings/{key}/summary/{summary_type}"),
    # ADR-003/ADR-025: архив не имел рабочего пути ни под снятым ключом, ни под
    # session (замер, personal-api-key.md FR-6/FR-9); под PAT путь не появился —
    # тот же управляемый отказ до сети.
    "list_archive": None,
    # ADR-029 Д5 (FR-4): семейство /api/conferencesHistory под PAT отвечает 403
    # (замер пилота 2026-12-14) — управляемый отказ до сети вместо сетевого 403;
    # то, что остаётся доступным (данные записи), называет текст отказа.
    "get_conference": None,
    # ADR-029 Д5: тот же класс — чат-сообщения живут под conferencesHistory;
    # отказ на входе оркестрации чата, ручная сборка пути удалена как мёртвый код.
    "get_chat_messages": None,
    # Дообогащение дуальным источником (get_recording + get_conference) решается
    # оркестрацией `get_full_participants`, не выделенным путём. Профиля нет
    # намеренно: оркестрация решается на уровне метода, не таблицы (Д7 — при
    # недоступности конференции явная деградация `incomplete=true`).
    "get_participants_full": None,
    # FR-17: внутренний путь, вне спеки, регистронезависим (постановка §5, живой GET).
    "get_room": EndpointProfile("/api/rooms/{room_name}"),
    # FR-18: внутренний путь, вне спеки, подтверждён под прежними режимами
    # (Ф-17–Ф-31 RES-003); под PAT — живая проба при приёмке (Д4, строка 10).
    "get_calendar": EndpointProfile("/api/calendar"),
    "create_meeting": EndpointProfile(
        # ГИПОТЕЗА (mainpart-ktalk-mcp.md:192-193, RES-003 Ф-38, не проверено живым POST):
        # путь с префиксом /api — mainpart документирует base_url = f"{space_url}/api" и
        # использует /calendar относительно него; предыдущая запись без /api была ошибкой
        # прочтения этого источника (ADR-007), не проверенным решением. Следующий боевой
        # POST под санкцией владельца — единственная проверка.
        # ГИПОТЕЗА (ADR-008, Д4 строка 11 ADR-029): доп. заголовок для мутирующих POST
        # под PAT не измерен — гипотеза переоткрывается, проверка только санкционированным
        # живым POST, в код впрок не ставится.
        "/api/calendar",
        mutating=True,
    ),
    # ADR-010 → ADR-029 Д6 (FR-5): ремап на `GET /api/Users` — старый справочник
    # контактов под PAT отвечает 403 (замер пилота), `/api/Users` жив (200); параметры
    # `query`/`top`/`fillInMeetingStatus`/`includeKiosks` у `/api/Users` те же имена.
    "search_contacts": EndpointProfile("/api/Users"),
    # ADR-011 §1: симметрично create_meeting — Ф-50, mutating=True; под PAT —
    # санкционированный живой POST при приёмке (Д4, строка 12).
    "cancel_meeting": EndpointProfile("/api/calendar/{id}/cancel", mutating=True),
}
