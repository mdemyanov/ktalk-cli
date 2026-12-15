"""AT-design: ADR-027 FR-I — границы окна `list-calendar` принимают ISO 8601
date-time, не только голую дату.

Покрывает `openspec/specs/calendar-window-reading/spec.md`, требование «Window
boundaries accept ISO 8601 date-time, not only a bare date» — AC-20 контракта
ADR-027-spec (три формы: `YYYY-MM-DDTHH:MM:SS`, `Z`-суффикс, UTC-смещение;
значение со временем сводится к календарной дате для сегментации).

Пирамида (контракт ADR-027-spec): unit-level CLI-парсер изолированно от сети —
проверка через `cli.main` с фиктивным API (`httpx_mock`), сетевых вызовов при
отказе парсинга не происходит вовсе.

Красные по замыслу: `cli_meetings_read.py::_list_calendar` парсит границы через
`date.fromisoformat` — любая форма со временем отклоняется `ValueError` ещё до
сети, тесты падают на `rc == 0`. Регрессия голой даты (`YYYY-MM-DD`) отдельным
тестом здесь не дублируется: она уже покрыта существующими CLI-тестами
`tests/test_fr39_calendar_inclusive_end.py` (зелёные и сегодня).

Сетап аутентификации — файл токена + `config.toml` (новый контур ADR-027),
а не `KTALK_*` переменные.

Классы обязательного покрытия (контракт QA-author):
- **Испорченный/опечатанный ввод** — не-ISO значение `--start`: отклонение
  самим инструментом до сети, сообщение называет значение, без traceback
  (тест ниже; компаньон-граница в нём же держит тест красным сегодня: валидная
  Z-форма обязана проходить — сегодня не проходит).
- **Замаскированный отказ** — N/A: парсинг границ либо принимает значение
  наблюдаемо (запрос уходит с датой), либо отклоняет с ненулевым кодом и
  сообщением; молчаливой подмены/фолбэка у этого контура нет.
"""

from __future__ import annotations

import os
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


def _setup_file_config(monkeypatch):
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


def _run_list_calendar(start: str, end: str) -> int:
    from ktalk_cli.cli import main

    return main(["list-calendar", "--start", start, "--end", end, "--json"])


@pytest.mark.httpx_mock(assert_all_responses_were_requested=False)
def test_ac20_datetime_with_time_component_accepted_and_reduced_to_date(
    monkeypatch, httpx_mock: HTTPXMock, capsys
):
    """AC-20: `YYYY-MM-DDTHH:MM:SS` принимается; для сегментации (целые дни)
    значение сводится к своей календарной дате — видно по параметрам запроса.
    Сегодня парсинг отклоняет форму до сети (мок-ответ не запрашивается —
    маркер pytest-httpx снимает teardown-строгость на переходный период)."""
    _setup_file_config(monkeypatch)
    httpx_mock.add_response(json={"items": []})

    rc = _run_list_calendar("2026-08-17T10:00:00", "2026-08-20T11:00:00")
    capsys.readouterr()

    assert rc == 0
    request = httpx_mock.get_requests()[0]
    assert request.url.params["start"] == "2026-08-17"
    # inclusive-end компенсация ADR-017 применяется к дате: 20-е → end=21-е
    assert request.url.params["end"] == "2026-08-21"


@pytest.mark.httpx_mock(assert_all_responses_were_requested=False)
def test_ac20_z_suffixed_datetime_accepted(monkeypatch, httpx_mock: HTTPXMock, capsys):
    """AC-20: `YYYY-MM-DDTHH:MM:SSZ` — принимается, не отклоняется как
    непарсибельное (сегодня отклоняется до сети — маркер pytest-httpx снимает
    teardown-строгость на переходный период)."""
    _setup_file_config(monkeypatch)
    httpx_mock.add_response(json={"items": []})

    rc = _run_list_calendar("2026-08-17T10:00:00Z", "2026-08-20")
    capsys.readouterr()

    assert rc == 0


@pytest.mark.httpx_mock(assert_all_responses_were_requested=False)
def test_ac20_datetime_with_utc_offset_accepted(
    monkeypatch, httpx_mock: HTTPXMock, capsys
):
    """AC-20: `YYYY-MM-DDTHH:MM:SS+03:00` (любое валидное смещение) —
    принимается (сегодня отклоняется до сети — маркер pytest-httpx снимает
    teardown-строгость на переходный период)."""
    _setup_file_config(monkeypatch)
    httpx_mock.add_response(json={"items": []})

    rc = _run_list_calendar("2026-08-17T10:00:00+03:00", "2026-08-20")
    capsys.readouterr()

    assert rc == 0


@pytest.mark.httpx_mock(assert_all_responses_were_requested=False)
def test_ac20_edge_unparsable_value_rejected_locally_before_network(
    monkeypatch, httpx_mock: HTTPXMock, capsys
):
    """Malformed/mistyped input: не-ISO значение отклоняется самим инструментом:
    ненулевой код, сообщение называет значение, ни одного сетевого вызова, без
    traceback. Компаньон-граница: валидная ISO-форма со временем обязана
    проходить — иначе отказ выше был бы «от любого не-bare-date», а не от
    непарсибельности (тот самый masked-класс наоборот)."""
    _setup_file_config(monkeypatch)

    rc = _run_list_calendar("17.08.2026", "2026-08-20")
    captured = capsys.readouterr()

    assert rc != 0
    assert "17.08.2026" in captured.err
    assert "Traceback" not in captured.err
    assert len(httpx_mock.get_requests()) == 0

    httpx_mock.add_response(json={"items": []})
    rc_ok = _run_list_calendar("2026-08-17T10:00:00Z", "2026-08-20")
    capsys.readouterr()
    assert rc_ok == 0
