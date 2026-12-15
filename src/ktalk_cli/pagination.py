"""Единый асинхронный итератор постраничного чтения (FR-9, FR-14) и 429-политика
конвейера sync (ADR-029 Д8, NFR-1).

`paginate_pages` — форма-независимый движок термination-логики: продолжает, пока
очередная страница непустая И следующий курсор истинный; останавливается на первом
же из двух отрицательных сигналов. Не полагается на конкретное имя поля пагинации
в ответе API — это и закрывает Ф-3 (`/api/recordings` не отдаёт `nextPageToken`).

`skip_pages` — offset-адаптер (список записей, архив, FR-9/FR-14): жёстко
клэмпит размер страницы в [1, 100] (закрывает регрессию `top=1000`, зонд Ф-2) и
продолжает по `skip`, пока очередной запрос не вернёт пустую страницу — намеренно
НЕ останавливается на «короткой», но непустой странице: домен ни разу не подтвердил,
что API отдаёт заведомо неполные непоследние страницы, а недоверие отсутствующему
полю (Ф-3) распространяется и на предположение «короткая = последняя».
Здесь же — единственное место повтора при 429: конвейер sync гоняет серии запросов
и упирается в лимит PAT (50 запросов/мин на пользователя, общий по всем его
токенам — PAT-спека), разовые команды повтор не получают (scoped-политика Д8):
429 доходит до них именованным `KTalkRateLimitError` после ровно одной попытки.

Числа повтора — решение, не замер (рамка честности — прецедент фолбэка 90 дней
ADR-027 §4); пересмотр — процесс калиброванных порогов (ADR-027 §4):

- `MAX_429_RETRIES = 5` — число повторов на страницу, конечное;
- `BACKOFF_BASE_SECONDS = 1.2` — база линейной паузы `base × attempt`
  (1.2, 2.4, 3.6, 4.8, 6.0 — ~18 с дополнительной задержки в худшем случае);
  арифметика от документированного лимита (60 с / 50 запросов = 1.2 с на запрос),
  не измерение. Без jitter в первой редакции; риск lockstep-пауз с другими
  токенами того же оператора принимается и пересматривается по живой
  эксплуатации тем же процессом, что любой калиброванный порог этого дерева.

`clip_to_window` — клиентское окно дат (Ф-15). API игнорирует `startFrom`/`startTo`:
зонд показал побитово одинаковую выдачу с фильтром и без него, а описания этих
параметров у v1 и v2 в спеке вдобавок зеркальны. Поэтому окно `--days` обеспечивает
клиент, а не сервер. Ранняя остановка опирается на `orderMode=byTimeNewFirst`
и проверена на пяти страницах подряд (Ф-16): порядок строго убывающий внутри
страницы и монотонный между страницами.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

from ktalk_cli.auth import KTalkRateLimitError

Cursor = Any
FetchPage = Callable[[Cursor | None], Awaitable[tuple[list[dict], Cursor | None]]]

MAX_429_RETRIES = 5
BACKOFF_BASE_SECONDS = 1.2


def clip_to_window(
    items: list[dict],
    start_from: str | None,
    *,
    date_key: str = "createdDate",
) -> tuple[list[dict], bool]:
    """Оставляет записи не старше `start_from`, сообщая, исчерпано ли окно.

    Возвращает `(kept, exhausted)`. `exhausted=True` означает, что страница
    содержала запись старше порога — при сортировке от новых к старым все
    последующие страницы заведомо вне окна и запрашивать их не нужно.

    Записи без разбираемой даты не отбрасываются: пустой `createdDate` — это
    неизвестность, а не «старая запись», и терять её молча нельзя.
    """
    if not start_from:
        return items, False
    kept: list[dict] = []
    exhausted = False
    for item in items:
        raw = (item.get(date_key) or "")[:10]
        if not raw:
            kept.append(item)
            continue
        if raw < start_from[:10]:
            exhausted = True
            continue
        kept.append(item)
    return kept, exhausted


async def paginate_pages(fetch_page: FetchPage) -> AsyncIterator[list[dict]]:
    """Обходит страницы через `fetch_page(cursor) -> (items, next_cursor)`."""
    cursor: Cursor | None = None
    while True:
        items, next_cursor = await fetch_page(cursor)
        if not items:
            return
        yield items
        if not next_cursor:
            return
        cursor = next_cursor


def skip_pages(
    fetch: Callable[[int, int], Awaitable[dict]],
    page_size: int = 100,
    items_key: str = "recordings",
) -> FetchPage:
    """Строит `fetch_page` для offset-пагинации поверх `fetch(skip, top) -> raw_dict`.

    Повтор при 429 живёт здесь (Д8): `KTalkRateLimitError` от классификации
    -> пауза `BACKOFF_BASE_SECONDS × attempt` -> тот же запрос; после
    `MAX_429_RETRIES` повторов последняя ошибка всплывает — её текст называет
    429 и лимит (50 запросов в минуту) как причину исчерпания, значение токена
    в ней отсутствует (NFR-3)."""
    page_size = max(1, min(int(page_size), 100))

    async def fetch_page(cursor: int | None) -> tuple[list[dict], int | None]:
        skip = cursor or 0
        attempt = 0
        while True:
            try:
                raw = await fetch(skip, page_size)
                break
            except KTalkRateLimitError:
                attempt += 1
                if attempt > MAX_429_RETRIES:
                    raise
                await asyncio.sleep(BACKOFF_BASE_SECONDS * attempt)
        items = raw.get(items_key) or []
        next_cursor = skip + len(items) if items else None
        return items, next_cursor

    return fetch_page
