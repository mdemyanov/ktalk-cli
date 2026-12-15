"""AT-design: ADR-027 — честный sync: окно от `last_synced` минус 1 день (фолбэк
первого запуска 90 дней), `expire_new` снят, ключ `expired` снят из `sync --json`,
`--dry-run` блокирует только по `only_in_existing`.

Покрывает `openspec/specs/registry-sync-window/spec.md` в редакции
`content/30-requirements/unified-config-and-honest-sync.md` FR-F/FR-G/FR-H —
AC-13..AC-19 контракта ADR-027-spec «Контракт с QA-author», плюс edge cases:
суточный оверлап (`_SYNC_OVERLAP_DAYS = 1`) и фолбэк первого запуска
(`_FIRST_SYNC_FALLBACK_DAYS = 90`).

Пирамида (контракт ADR-027-spec): integration — реальный `Registry` (SQLite) и
фиктивный API (`httpx_mock`), полный путь от CLI-аргументов до записи в реестр
(e2e по прецеденту существующих sync-тестов пакета); unit — `dry_run_report` и
`_window_start` как задокументированные в ADR-027-spec интерфейсы (§«Окно и
запас» называет сигнатуру `_window_start(days, last_synced)` явно).

Красные по замыслу: сегодня старое поведение живо — `cmd_sync` вызывает
`reg.expire_new(days=args.days)` и печатает ключ `expired` в `--json`; `--days`
имеет `default=7` (cli.py:111), окно по умолчанию фиксированное;
`dry_run_report` блокирует по `only_in_fetched`; `_window_start` принимает один
аргумент. Тесты падают именно на этом.

Сетап аутентификации — файл токена + `config.toml` (новый контур ADR-027),
а не `KTALK_*` переменные: те после реализации не читаются вовсе, и тесты,
написанные на них, стали бы ложно-зелёными/ложно-красными.

Классы обязательного покрытия (контракт QA-author):
- **Испорченный/опечатанный ввод** — N/A для этого контура: `sync` не принимает
  от пользователя ни идентификатор записи, ни сегмента URL, ни поискового запроса
  (`--days N` — целое, валидация argparse; `--db` — предмет FR-23, уже покрыт
  `tests/test_config.py`).
- **Замаскированный отказ** — AC-13/AC-16 и есть этот класс: молчаливое списание
  статуса и молчаливая потеря записей в разрыве между sync — те самые исходные
  дефекты, которые это требование снимает.
"""

from __future__ import annotations

import json
import os
from datetime import date, timedelta
from pathlib import Path

import pytest
from pytest_httpx import HTTPXMock

_LEGACY_VARS = (
    "KTALK_SESSION_TOKEN",
    "KTALK_PERSONAL_API_KEY",
    "KTALK_REGISTRY_DB",
    "KTALK_BASE_URL",
    "KTALK_TOKEN_FILE",
)


def _api_recording(rid: str, days_ago: int, title: str = "Встреча") -> dict:
    day = (date.today() - timedelta(days=days_ago)).isoformat()
    return {
        "id": rid,
        "key": rid,
        "title": title,
        "createdDate": f"{day}T10:00:00Z",
        "duration": 60,
        "participantsCount": 0,
        "participants": [],
    }


def _setup_file_config(monkeypatch):
    """Рабочая конфигурация нового контура: файл токена + `config.toml`, без
    единой `KTALK_*` в окружении (снятые переменные после ADR-027 не читаются)."""
    for name in _LEGACY_VARS:
        monkeypatch.delenv(name, raising=False)
    from ktalk_cli.token_file import write_token

    write_token("talkusr.FILEtoken00000000001a")
    root = Path(os.environ["XDG_CONFIG_HOME"]) / "ktalk-mcp"
    root.mkdir(parents=True, exist_ok=True)
    (root / "config.toml").write_text(
        'schema_version = 1\n\n[talk]\nbase_url = "https://test.ktalk.ru"\n',
        encoding="utf-8",
    )


def _run_sync(db: Path, extra: list[str]) -> int:
    from ktalk_cli.cli import main

    return main(["--db", str(db), "sync", *extra])


def _days_ago(n: int) -> str:
    return (date.today() - timedelta(days=n)).isoformat()


# --- AC-13/AC-14: sync не меняет статусы, `expired` снят --------------------------


def test_ac13_new_record_older_than_window_keeps_its_status(
    monkeypatch, tmp_path, httpx_mock: HTTPXMock, capsys
):
    """AC-13: запись `new` старше текущего окна sync остаётся `new` — механизм
    списания в `skipped` (`expire_new`) снят целиком, не ослаблен."""
    _setup_file_config(monkeypatch)
    db = tmp_path / "r.db"

    from ktalk_cli.registry import Registry

    with Registry(db) as reg:
        reg.upsert_recording(
            {"recording_id": "OLD-1", "name": "Старая", "date": _days_ago(100)},
            now=_days_ago(100),
        )

    httpx_mock.add_response(json={"recordings": []})
    rc = _run_sync(db, ["--days", "7", "--json"])
    capsys.readouterr()

    assert rc == 0
    with Registry(db) as reg:
        status = reg.get_recording("OLD-1")["status"]
    assert status == "new", (
        "sync не меняет статус существующей записи ни при каком окне — "
        "`expire_new` снят (ADR-027 п.4, FR-F)"
    )


def test_ac14_sync_json_carries_no_expired_key(
    monkeypatch, tmp_path, httpx_mock: HTTPXMock, capsys
):
    """AC-14: ответ `sync --json` описывает синхронизацию (`synced`, `inserted`,
    `updated`, `stats`) — ключа `expired` нет, потому что смены статуса нет."""
    _setup_file_config(monkeypatch)
    db = tmp_path / "r.db"

    httpx_mock.add_response(json={"recordings": []})
    rc = _run_sync(db, ["--days", "7", "--json"])
    out = json.loads(capsys.readouterr().out)

    assert rc == 0
    assert "expired" not in out
    assert {"synced", "inserted", "updated", "stats"} <= set(out)


# --- AC-15/AC-16: окно по умолчанию от last_synced, поля обновляются --------------


@pytest.mark.httpx_mock(assert_all_responses_were_requested=False)
def test_ac15_existing_record_non_status_fields_refreshed_status_untouched(
    monkeypatch, tmp_path, httpx_mock: HTTPXMock, capsys
):
    """AC-15: запись уже в реестре, API отдаёт новое имя — поле обновляется,
    статус (`done`) не тронут. Окно от `last_synced` (30 дней назад) покрывает
    запись 10-дневной давности — при старом фиксированном окне 7 дней она была
    бы отсечена и НЕ обновлена (masked-класс: тихо протухшие поля). Сегодня
    отсечение на первой же странице останавливает пагинацию, и вторая
    (пустая) мок-страница не запрашивается — маркер pytest-httpx снимает
    teardown-строгость на переходный период."""
    _setup_file_config(monkeypatch)
    db = tmp_path / "r.db"

    from ktalk_cli.registry import Registry

    with Registry(db) as reg:
        reg.upsert_recording(
            {"recording_id": "R1", "name": "Старое имя", "date": _days_ago(10)},
            now=_days_ago(10),
        )
        reg.set_status("R1", "done")
        reg.set_meta("last_synced", _days_ago(30))

    httpx_mock.add_response(
        json={"recordings": [_api_recording("R1", 10, title="Новое имя")]}
    )
    httpx_mock.add_response(json={"recordings": []})
    rc = _run_sync(db, ["--json"])
    capsys.readouterr()

    assert rc == 0
    with Registry(db) as reg:
        rec = reg.get_recording("R1")
    assert rec["name"] == "Новое имя"
    assert rec["status"] == "done"


@pytest.mark.httpx_mock(assert_all_responses_were_requested=False)
def test_ac16_gap_longer_than_old_fixed_default_loses_no_records(
    monkeypatch, tmp_path, httpx_mock: HTTPXMock, capsys
):
    """AC-16: `sync` без `--days` после разрыва в 60 дней от `last_synced` —
    запись 30-дневной давности (внутри разрыва, вне старого дефолта 7 дней)
    обязана попасть в реестр: нижняя граница — `last_synced` минус 1 день.
    Сегодня запись отсекается на первой странице, вторая мок-страница не
    запрашивается — маркер pytest-httpx снимает teardown-строгость."""
    _setup_file_config(monkeypatch)
    db = tmp_path / "r.db"

    from ktalk_cli.registry import Registry

    with Registry(db) as reg:
        reg.set_meta("last_synced", _days_ago(60))

    httpx_mock.add_response(json={"recordings": [_api_recording("GAP-1", 30)]})
    httpx_mock.add_response(json={"recordings": []})
    rc = _run_sync(db, ["--json"])
    capsys.readouterr()

    assert rc == 0
    with Registry(db) as reg:
        assert reg.get_recording("GAP-1") is not None, (
            "окно по умолчанию — от `last_synced` минус 1 день (ADR-027 п.4), "
            "не фиксированные 7 дней"
        )


# --- AC-17 + edge: сигнатура _window_start (ADR-027-spec §«Окно и запас») ---------


def test_ac17_explicit_days_overrides_last_synced_lower_bound():
    """AC-17: явный `--days N` полностью перекрывает `last_synced`-дефолт —
    нижняя граница ровно N дней назад от сегодня, независимо от метки."""
    from ktalk_cli.cli_sync import _window_start

    expected = (date.today() - timedelta(days=30)).isoformat()
    assert _window_start(30, _days_ago(60)) == expected


def test_edge_overlap_window_start_is_last_synced_minus_one_day():
    """Edge case контракта (вопрос координатора): запись, родившаяся до
    `last_synced`, но появившаяся в API позже, — суточный запас: нижняя граница
    `last_synced - 1 день`, сравнение по календарной дате."""
    from ktalk_cli.cli_sync import _window_start

    assert _window_start(None, _days_ago(10)) == _days_ago(11)


def test_edge_first_sync_fallback_window_is_90_days():
    """Фолбэк первого запуска (ADR-027 п.4, решение с запасом): пустой
    `last_synced` и нет `--days` — нижняя граница 90 дней назад."""
    from ktalk_cli.cli_sync import _window_start

    assert _window_start(None, None) == _days_ago(90)


# --- AC-18/AC-19: --dry-run блокирует только по only_in_existing -------------------


def test_ac18_new_only_identifiers_do_not_block():
    """AC-18: `only_in_fetched` без `only_in_existing` — обычный случай новых
    записей upstream, не дрейф: `ok` истинно. Граница: блокировка по
    `only_in_existing` сохраняется и в смешанном случае."""
    from ktalk_cli.reconciliation import dry_run_report

    report = dry_run_report(["A", "NEW-1"], ["A"])
    assert report["ok"] is True, (
        "новые идентификаторы upstream — не расхождение: блокировка только по "
        "`only_in_existing` (ADR-027-spec, правка reconciliation.py)"
    )
    mixed = dry_run_report(["A", "NEW-1"], ["A", "GONE-1"])
    assert mixed["ok"] is False


def test_ac18_dry_run_new_only_exits_zero(
    monkeypatch, tmp_path, httpx_mock: HTTPXMock, capsys
):
    """AC-18 (CLI-гейт): реестр содержит подмножество свежей выборки — сухой
    прогон завершается кодом 0, боевая синхронизация не блокируется."""
    _setup_file_config(monkeypatch)
    db = tmp_path / "r.db"

    from ktalk_cli.registry import Registry

    with Registry(db) as reg:
        reg.upsert_recording(
            {"recording_id": "SAME-1", "name": "Была", "date": _days_ago(0)},
            now=_days_ago(0),
        )

    httpx_mock.add_response(
        json={"recordings": [_api_recording("SAME-1", 0), _api_recording("NEW-1", 0)]}
    )
    httpx_mock.add_response(json={"recordings": []})
    rc = _run_sync(db, ["--days", "7", "--dry-run", "--json"])
    capsys.readouterr()

    assert rc == 0


def test_ac19_ids_missing_from_fetched_window_still_block(
    monkeypatch, tmp_path, httpx_mock: HTTPXMock, capsys
):
    """AC-19: запись реестра внутри окна сверки отсутствует в свежей выборке —
    риск потери/перенумерации: `ok` ложно, идентификатор назван, код ненулевой.

    Окно сверки обязано совпадать с окном выборки (та же `_window_start`:
    без `--days` — от `last_synced`): здесь `last_synced` 20 дней назад, запись
    10-дневной давности — внутри окна сверки; при старом фиксированном дефолте
    7 дней она была бы молча исключена из сравнения (masked-класс)."""
    _setup_file_config(monkeypatch)
    db = tmp_path / "r.db"

    from ktalk_cli.registry import Registry

    with Registry(db) as reg:
        reg.upsert_recording(
            {"recording_id": "GONE-1", "name": "Пропала", "date": _days_ago(10)},
            now=_days_ago(10),
        )
        reg.set_meta("last_synced", _days_ago(20))

    httpx_mock.add_response(json={"recordings": []})
    rc = _run_sync(db, ["--dry-run", "--json"])
    out = json.loads(capsys.readouterr().out)

    assert rc != 0
    assert "GONE-1" in out["only_in_existing"]
