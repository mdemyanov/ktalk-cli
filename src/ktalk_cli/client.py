"""Async HTTP client for KTalk API — профиль эндпоинтов, диагностика 401/403/429,
диагностика токена (ADR-029: единственный режим — персональный токен доступа, PAT).

Таблица профиля/DTO/нормализаторы вынесены в `ktalk_cli.auth` (гейт C13); публичные
имена, которые тесты и остальной код ожидают именно из `ktalk_cli.client`
(`AuthStatus`, `normalize_list_session`, `normalize_list_apikey`, ...), реэкспортированы
ниже — расположение импорта не влияет на видимость атрибута модуля.
"""

from __future__ import annotations

import httpx

from ktalk_cli.auth import (  # noqa: F401 - реэкспорт публичного контракта модуля
    OPERATION_LABELS,
    OPERATION_PROFILES,
    AuthContext,
    AuthStatus,
    EndpointProfile,
    KTalkAuthError,
    KTalkError,
    KTalkNotFoundError,
    KTalkRateLimitError,
    KTalkScopeError,
    KTalkWriteAuthMismatchError,
    OperationNotAvailableError,
    classify_response,
    merge_participants,
    normalize_list_apikey,
    normalize_list_session,
    quote_path_param,
    resolve_chat_channel,
)
from ktalk_cli.config import Settings
from ktalk_cli.pagination import paginate_pages, skip_pages


class KTalkClient:
    """Async HTTP client for KTalk API.

    Usage::

        async with KTalkClient(base_url, session_token=...) as client:
            recordings = await client.list_recordings()

    ADR-029 (Д3): единственный транспорт credential — заголовок `X-Auth-Token`
    со значением целиком (префикс `talkusr.` входит), настраивается один раз при
    конструировании, не проверяется на каждый запрос. Query-параметра с секретом
    больше нет: он попадал в URL и серверные логи, заголовок этот канал снимает.
    Заголовок уровня клиента применяется к каждому запросу — включая потоковое
    скачивание и пробу живости.
    """

    def __init__(
        self,
        base_url: str,
        session_token: str | None = None,
    ) -> None:
        self._auth = AuthContext.resolve(session_token=session_token)
        # Авторизация в этом клиенте — только заголовок `X-Auth-Token` (Д3),
        # cookie-jar нигде не читается. Без явной зачистки httpx.AsyncClient по
        # умолчанию копит Set-Cookie между запросами одного инстанса (httpx не даёт
        # конструктору флага "без cookie" — `cookies=` принимает jar/dict, не bool) —
        # контрольный вызов ADR-004/diagnose_undocumented_failure после проваленного
        # мутирующего POST унаследовал бы cookie именно этого провала (DEV-007),
        # теряя независимость диагностики от отказа, который она проверяет.
        self._client = httpx.AsyncClient(
            base_url=base_url,
            headers={"X-Auth-Token": self._auth.credential},
            timeout=30.0,
        )
        # Хук ставится после конструирования — сам себе замыкание на `self._client`,
        # httpx извлекает Set-Cookie до вызова response-хуков (`Cookies.extract_cookies`
        # в `_send_single_request` отрабатывает раньше), поэтому зачистка здесь не
        # мешает уже полученному ответу — снимает cookie только со следующего запроса.
        self._client.event_hooks["response"] = [self._forget_response_cookies]

    async def _forget_response_cookies(self, _response: httpx.Response) -> None:
        self._client.cookies.clear()

    @classmethod
    def from_settings(cls, settings: Settings) -> KTalkClient:
        # ADR-027: единственная точка конструирования клиента из Settings.
        # `settings.base_url` (не сырое поле) — отказ резолюции адреса
        # срабатывает до `httpx.AsyncClient(...)`, то есть до сети (FR-B AC3).
        # Credential разрешается первым: при отсутствии значения честнее
        # назвать команду `ktalk token set` (FR-E, AC-11), а не адрес —
        # порядок вычисления аргументов здесь предметный, не стилистический.
        credential = settings.auth_credential
        return cls(
            base_url=settings.base_url,
            session_token=credential,
        )

    async def __aenter__(self) -> KTalkClient:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self._client.aclose()

    def stream(self, method: str, url: str):
        """Потоковый запрос без буферизации целиком (FR-7 AC4) — для `download.py`."""
        return self._client.stream(method, url)

    def check_response(self, response: httpx.Response) -> None:
        """Публичная обёртка над `_classify` — для потоковых вызовов вне `_call`."""
        self._classify(response)

    def _profile_for(self, operation: str) -> EndpointProfile:
        """ADR-025: таблица плоская (операция -> профиль|None) — единственный
        режим не с чем сравнивать, отказ безусловный. ADR-029 Д5: текст отказа
        называет операцию человечьими словами, её недоступность под PAT и то,
        что остаётся доступным (данные записи через `get_recording`); значение
        токена в тексте отсутствует (NFR-3)."""
        profile = OPERATION_PROFILES.get(operation)
        if profile is None:
            raise OperationNotAvailableError(self._unavailable_message(operation))
        return profile

    @staticmethod
    def _unavailable_message(operation: str) -> str:
        label = OPERATION_LABELS.get(operation, operation)
        return (
            f"Операция «{label}» недоступна под PAT: рабочего пути в персональном "
            "доступе для неё нет. Данные записи остаются доступны через "
            "get_recording — транскрипт, summary и участники записи."
        )

    def _classify(self, response: httpx.Response) -> None:
        """Логика вынесена в `auth.classify_response` (гейт C13) — не зависит от
        `self`, только от статус-кода (ADR-025: `mode`/`required_scope` сняты)."""
        classify_response(response)

    async def _call(self, operation: str, params: dict) -> dict:
        profile = self._profile_for(operation)
        path = profile.path_template.format(**{k: quote_path_param(v) for k, v in params.items()})
        response = await self._client.get(path)
        self._classify(response)
        return response.json()

    async def list_recordings(
        self,
        *,
        query: str | None = None,
        start_from: str | None = None,
        start_to: str | None = None,
        top: int = 30,
        skip: int = 0,
        order_mode: str = "byTimeNewFirst",
        page_token: str | None = None,
        title: str | None = None,
    ) -> dict:
        profile = self._profile_for("list_recordings")
        params: dict = {"top": top, "orderMode": order_mode}
        if query is not None:
            params["query"] = query
        if start_from is not None:
            params["startFrom"] = start_from
        if start_to is not None:
            params["startTo"] = start_to
        if title is not None:
            params["title"] = title
        if skip:
            params["skip"] = skip
        response = await self._client.get(profile.path_template, params=params)
        self._classify(response)
        return response.json()

    async def get_recording(self, recording_key: str) -> dict:
        return await self._call("get_recording", {"key": recording_key})

    async def get_transcript(self, recording_key: str) -> dict:
        return await self._call("get_transcript", {"key": recording_key})

    async def get_summary(self, recording_key: str) -> dict:
        return await self._call("get_summary", {"key": recording_key})

    async def get_summary_by_type(self, recording_key: str, summary_type: str) -> dict:
        return await self._call(
            "get_summary_by_type", {"key": recording_key, "summary_type": summary_type}
        )

    async def list_archive(
        self,
        *,
        from_date: str,
        to_date: str,
        room_names: list[str] | None = None,
        page_size: int = 100,
    ) -> list[dict]:
        profile = self._profile_for("list_archive")

        async def raw_fetch(skip: int, top: int) -> dict:
            params: dict = {"fromDate": from_date, "toDate": to_date, "skip": skip, "take": top}
            if room_names:
                params["roomName"] = room_names
            response = await self._client.get(profile.path_template, params=params)
            self._classify(response)
            return response.json()

        fetch_page = skip_pages(raw_fetch, page_size=page_size, items_key="conferences")
        out: list[dict] = []
        async for page in paginate_pages(fetch_page):
            out.extend(page)
        return out

    async def get_conference(self, conference_key: str) -> dict:
        return await self._call("get_conference", {"key": conference_key})

    async def get_full_participants(self, recording_key: str) -> dict:
        """Полный состав участников (FR-8): объединение get_recording +
        get_conference (ADR-003-spec, п.2 «Закрытые открытые вопросы BA»), с явным
        `incomplete`, если всё равно короче `participantsCount`.

        ADR-029 Д7 (FR-6): недоступность conference-источника под PAT (Д5 —
        управляемый отказ) оркестрация переживает — участники recording-источника,
        `incomplete=true`, статус не ошибка. Перехватывается ТОЛЬКО
        `OperationNotAvailableError` конференции; сетевые ошибки и прочие отказы
        `get_conference`/`get_recording` всплывают, не глотаются."""
        detail = await self.get_recording(recording_key)
        conference_key = detail.get("conferenceKey") or recording_key
        try:
            conference = await self.get_conference(conference_key)
            conf_participants = (conference.get("artifacts") or {}).get("participants") or []
        except OperationNotAvailableError:
            conf_participants = []
        merged = merge_participants(detail.get("participants") or [], conf_participants)
        count = detail.get("participantsCount", len(merged))
        return {"participants": merged, "incomplete": len(merged) < count}

    async def get_chat_messages(
        self,
        recording_key: str | None = None,
        conference_key: str | None = None,
        channel: str | None = None,
    ) -> list[dict]:
        """Чат-оркестрация (FR-10) → ADR-029 Д5 (FR-4): под PAT семейство
        conferencesHistory недоступно — управляемый отказ на ВХОДЕ оркестрации,
        до любых подзапросов (резолв записи/канала не выполняется). Ручная сборка
        пути `.../chat/messages` удалена как мёртвый код: после входного отказа
        она неисполнима (прецедент ADR-025 §4). Ниже исполнения нет:
        `_profile_for` для None-профиля поднимает отказ безусловно."""
        self._profile_for("get_chat_messages")

    async def get_auth_status(self) -> AuthStatus:
        return await self._auth_status_pat()

    async def _auth_status_pat(self) -> AuthStatus:
        """FR-44: пробный запрос, не имитация — `alive` отражает исход именно его.

        ADR-029 Д9 (NFR-2): проба живости — `GET /api/Users/profile` (PAT-спека:
        профиль текущего пользователя и срок действия его сессии), не список
        записей. Разведение 401/403 сохраняется (ADR-025): 401 — токен истёк или
        отозван, путь починки один (выпустить ключ); 403 — токен рабочий, не
        хватает прав на пробную операцию. `sessionExpiresAt: null` (для PAT он
        null всегда): срок из API не читается — текст говорит это прямо, без
        «оставшегося срока».

        Непарсящееся тело (`response.json()` поднимает `json.JSONDecodeError`,
        подкласс `ValueError`) перехватывается отдельно от `KTalkAuthError` —
        не всплывает сырым текстом до `main()`; сетевые ошибки не перехватываются
        вовсе — сетевой сбой не превращается в вердикт «токен мёртв»."""
        try:
            response = await self._client.get("/api/Users/profile")
            self._classify(response)
            response.json()
        except KTalkAuthError as exc:
            if getattr(exc, "status_code", None) == 403:
                # 403 на пробном запросе — не отказ токена, а нехватка прав на саму
                # пробную операцию (ADR-025 «Разведение 401/403», Д9).
                return AuthStatus(
                    alive=True,
                    note=(
                        "Доступ запрещён: у текущего токена нет прав на пробную "
                        "операцию (профиль пользователя). Токен при этом рабочий — "
                        "обновлять его не нужно."
                    ),
                )
            return AuthStatus(
                alive=False,
                note=(
                    "Токен истёк или отозван. Единственный путь починки — выпустить "
                    "новый персональный токен доступа: Настройки Толка → раздел "
                    "«API ключи» → «Выпустить ключ» (срок ≤ 1 года; ≤ 10 активных "
                    "ключей; значение показывается один раз — сохранить сразу), "
                    "затем `ktalk token set -`."
                ),
            )
        except ValueError:
            return AuthStatus(
                alive=False,
                note="Ответ пробного запроса не удалось разобрать — судить о токене нельзя.",
            )
        return AuthStatus(
            alive=True,
            note=(
                "Токен рабочий (проба GET /api/Users/profile). Срок действия PAT из "
                "API не читается (sessionExpiresAt: null) — срок задаётся при выпуске "
                "ключа: Настройки Толка → раздел «API ключи»."
            ),
        )


_shared_client: KTalkClient | None = None


def get_shared_client() -> KTalkClient:
    """Singleton клиента для MCP-инструментов (было `server.py::_get_client`)."""
    global _shared_client
    if _shared_client is None:
        _shared_client = KTalkClient.from_settings(Settings())
    return _shared_client
