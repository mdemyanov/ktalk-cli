"""AT-design: PAT — единственный режим: форма значения, снятие session-транспорта,
хранение без послаблений (ktalk-plugin-6q4, срез S1; ADR-029 Д2, Д11).

Спека: openspec/specs/pat-only-auth/spec.md (Requirements 1, 3, 10). Требование:
docs/20-requirements/2026-12-14-pat-migration.md, FR-1/FR-3/NFR-4.

Уровень — unit (ADR-029 «Contract with QA-author»: группа Д2/Д11 + grep-стабы FR-3).
Сеть не вызывается ни одним тестом файла.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path, PosixPath

import pytest

# Синтетические фикстуры ФОРМЫ (не боевые значения): боевой ключ пилота — 40
# символов суммарно (8 префикс + 32 хвост); здесь та же форма.
PAT_DUMMY = "talkusr." + "a" * 38
PAT_TAIL_MIN = "talkusr." + "b" * 16  # нижняя граница хвоста (Д2.1)
PAT_TAIL_MAX = "talkusr." + "c" * 60  # верхняя граница хвоста (Д2.1)
PAT_TAIL_SHORT = "talkusr." + "d" * 15  # хвост короче 16 — ни PAT, ни отставная форма
PAT_TAIL_LONG = "talkusr." + "e" * 61  # хвост длиннее 60 — ни PAT, ни отставная форма
# Отставная session-форма: одно слово из букв и цифр, без точки (16-64).
RETIRED_FORM_DUMMY = "retiredsessiontoken00000000001a"
RETIRED_FORM_64 = "r" * 64  # отставная форма на верхней границе 64
# Не по форме ни так, ни эдак: есть не-буквы, длина в допустимом коридоре.
NO_FORM_DUMMY = "abc def 123456789012345"


def _write_raw_token(value: str) -> Path:
    """Кладёт значение в файл токена с правами 0600 — как `ktalk token set`,
    минуя валидатор: предмет тестов этого файла — ЧТЕНИЕ/диагностика значения,
    а не запись (запись проверяют тесты SC-FR1-1/SC-FR1-3)."""
    from ktalk_cli.token_file import token_path

    path = token_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")
    path.chmod(0o600)
    return path


# --- SC-FR1-1 / SC-NFR4-1: PAT-форма принимается, гарантии хранения прежние ---------


def test_fr1_1_write_accepts_pat_form_and_keeps_0600_0700():
    """SC-FR1-1 + SC-NFR4-1 (FR-1 AC1, NFR-4 AC1, Д2/Д11): значение по форме PAT
    (40 символов, префикс внутри) проходит запись; файл 0600 в каталоге 0700;
    прочитанное значение совпадает с записанным целиком, префикс входит."""
    from ktalk_cli.token_file import read_token, token_path, write_token

    path = write_token(PAT_DUMMY)
    assert path == token_path()
    st_mode = stat.S_IMODE(path.stat().st_mode)
    assert st_mode == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert read_token() == PAT_DUMMY


@pytest.mark.parametrize(
    "value",
    [PAT_TAIL_MIN, PAT_TAIL_MAX],
)
def test_fr1_1_pat_tail_boundaries_16_and_60_accepted(value):
    """SC-FR1-1/SC-FR1-3 (edge ADR-029, Д2.1 дословно): хвост 16 и 60 — принимается;
    15 и 61 — отказ до записи. Границы не выводятся заново."""
    from ktalk_cli.token_file import token_path, write_token

    write_token(value)
    assert token_path().read_text(encoding="utf-8") == value


@pytest.mark.parametrize(
    "value",
    [PAT_TAIL_SHORT, PAT_TAIL_LONG],
)
def test_fr1_3_pat_tail_out_of_bounds_rejected_before_write(value):
    """SC-FR1-3 (edge ADR-029): хвост 15/61 — отказ до записи; текст называет
    длину и правило, не значение (пара к принимающим границам выше)."""
    from ktalk_cli.token_file import token_path, write_token

    with pytest.raises(ValueError) as exc_info:
        write_token(value)
    message = str(exc_info.value)
    assert value not in message
    assert "длин" in message.lower()
    assert not token_path().exists()


# --- SC-FR1-2: отставная session-форма диагностируется, не подаётся -----------------


def test_fr1_2_retired_session_form_verdict_not_usable_named_by_advice():
    """SC-FR1-2 (FR-1 AC2, Д2): значение отставной session-формы в файле —
    `usable=False`, причина `retired_session_form`; совет называет форму отставной
    и единственный путь починки (выпустить PAT, `ktalk token set -`); значение
    нигде не печатается."""
    from ktalk_cli.token_file import status_payload

    _write_raw_token(RETIRED_FORM_DUMMY)
    payload = status_payload()
    assert payload["usable"] is False
    assert payload["cause"] == "retired_session_form"
    advice = payload["advice"] or ""
    assert "talkusr." in advice
    assert "ktalk token set" in advice
    assert RETIRED_FORM_DUMMY not in advice
    assert RETIRED_FORM_DUMMY not in str(payload)


def test_fr1_2_retired_form_boundary_64_chars_is_retired_not_bad_content():
    """SC-FR1-2 (edge ADR-029, Д2): отставная форма длиной ровно 64 различима как
    отставная (`retired_session_form`), а не как «не по форме» — и не пригодна."""
    from ktalk_cli.token_file import status_payload

    _write_raw_token(RETIRED_FORM_64)
    payload = status_payload()
    assert payload["usable"] is False
    assert payload["cause"] == "retired_session_form"


def test_fr1_2_form_sets_are_disjoint_classification_unambiguous():
    """Инвариант Д2 (сторож, зелёный с рождения): множества форм дизъюнктны —
    PAT-форма содержит точку, отставной класс точки не допускает; классификация
    значения никогда не двусмысленна, порядок проверок не влияет на вердикт.
    (Пригодность PAT-значения — предмет SC-FR1-1, здесь не утверждается.)"""
    from ktalk_cli.token_file import status_payload

    _write_raw_token(PAT_DUMMY)
    assert status_payload()["cause"] != "retired_session_form"

    _write_raw_token(RETIRED_FORM_DUMMY)
    assert status_payload()["usable"] is False

    _write_raw_token(PAT_TAIL_SHORT)
    hybrid = status_payload()
    assert hybrid["usable"] is False
    assert hybrid["cause"] != "retired_session_form"


# --- SC-FR1-3: не по форме — отказ до записи, длина и правило, session-литерала нет --


def test_fr1_3_rejects_no_form_value_before_write_naming_rule_not_value_no_session_hint():
    """SC-FR1-3 (FR-1 AC3, Д2): значение не по форме — отказ до записи; текст
    называет длину и правило, не значение; подсказка `localStorage.session`
    (session-эры литерал) заменена путём выпуска PAT — Настройки Толка →
    раздел «API ключи»."""
    from ktalk_cli.token_file import token_path, write_token

    with pytest.raises(ValueError) as exc_info:
        write_token(NO_FORM_DUMMY)
    message = str(exc_info.value)
    assert NO_FORM_DUMMY not in message
    assert "длин" in message.lower()
    assert "localStorage" not in message
    assert "API ключ" in message
    assert not token_path().exists()


# --- SC-FR3-1: ни одного пути сборки запроса с sessionToken --------------------------


def test_fr3_1_no_sessiontoken_literal_in_package_sources():
    """SC-FR3-1 (FR-3 AC1, Д3): после снятия session-режима в исходниках пакета
    не остаётся пути сборки запроса, добавляющего `sessionToken` в query —
    grep-стаб по `src/`."""
    src = Path(__file__).parents[1] / "src"
    offenders = [
        str(path)
        for path in sorted(src.rglob("*.py"))
        if "sessionToken" in path.read_text(encoding="utf-8", errors="ignore")
    ]
    assert offenders == [], (
        "session-транспорт снят (FR-3 AC1): ни один путь сборки запроса не несёт "
        f"sessionToken — найдено в: {offenders}"
    )


def test_fr3_1_settings_field_renamed_pat_neutral():
    """SC-FR3-1 (гигиена имён Д1 ADR-029): поле `Settings.ktalk_session_token`
    переименовано в `ktalk_token` — внутренние имена не утверждают session как
    живой режим (grep-стаб по `src/`)."""
    src = Path(__file__).parents[1] / "src"
    offenders = [
        str(path)
        for path in sorted(src.rglob("*.py"))
        if "ktalk_session_token" in path.read_text(encoding="utf-8", errors="ignore")
    ]
    assert offenders == [], (
        "гигиена имён Д1: Settings.ktalk_session_token -> ktalk_token — "
        f"старое имя осталось в: {offenders}"
    )


# --- SC-FR3-2: env/.env не читаются, файл — единственный держатель -------------------


def test_fr3_2_env_vars_and_dotenv_not_read_pat_file_is_sole_holder(monkeypatch, tmp_path):
    """SC-FR3-2 (FR-3 AC2; ADR-027 держится без регресса, Д1): при заданных
    `KTALK_SESSION_TOKEN` и `.env` в рабочем каталоге credential приходит из
    файла с PAT-значением — окружение источником не становится ни на одном шаге."""
    monkeypatch.setenv("KTALK_SESSION_TOKEN", "envsourcenotread00001")
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text(
        "KTALK_SESSION_TOKEN=envdotensourcenotread1\n", encoding="utf-8"
    )
    _write_raw_token(PAT_DUMMY)

    from ktalk_cli.config import Settings

    assert Settings().auth_credential == PAT_DUMMY


# --- SC-NFR4-2/3: хранение без послаблений, развилка os.name, симлинк ----------------


def _pin_path_to_posix(monkeypatch) -> None:
    """Ось платформы (NFR-26, приём test_windows_native_auth.py): `os.name` плюс
    пришпиливание `Path` к POSIX-классу — диспетчер `Path.__new__` читает живой
    `os.name`, и без пришпиливания nt-ось падает на stdlib, а не на контракте."""
    monkeypatch.setattr(os, "name", "nt")
    real_new = Path.__new__

    def _posix_new(cls, *args, **kwargs):  # noqa: ANN002, ANN003 - сигнатура __new__
        if cls is Path:
            cls = PosixPath
        return real_new(cls, *args, **kwargs)

    monkeypatch.setattr(Path, "__new__", _posix_new)


def test_nfr4_2_wide_posix_rights_read_as_absent_fork_preserved(monkeypatch):
    """SC-NFR4-2 (NFR-4 AC2, Д11): права шире 0600 (POSIX) читаются как
    «файла нет» с chmod-советом; платформенная развилка `os.name` сохраняется —
    на nt барьер 0600 не применяется (ADR-028 пакета) и значение читается."""
    from ktalk_cli.token_file import _verdict, read_token, status_payload

    path = _write_raw_token(PAT_DUMMY)
    path.chmod(0o644)
    assert os.name != "nt"
    assert read_token() is None
    payload = status_payload()
    assert payload["cause"] == "wide_mode"
    assert "chmod 600" in (payload["advice"] or "")

    _pin_path_to_posix(monkeypatch)
    token, _mode, cause = _verdict()
    assert token == PAT_DUMMY
    assert cause is None


def test_nfr4_3_xdg_path_unchanged_and_symlinked_parent_refused(monkeypatch, tmp_path):
    """SC-NFR4-3 (NFR-4 AC3, Д11): путь файла — XDG-конвенция без изменений;
    симлинк-родитель отвергается на записи — отказ называет симлинк, а не форму
    значения (порядок барьеров: форма уже принята)."""
    from ktalk_cli.token_file import token_path, write_token

    assert token_path() == Path(os.environ["XDG_CONFIG_HOME"]) / "ktalk-mcp" / "token"

    real = tmp_path / "real-dir"
    real.mkdir()
    link = tmp_path / "link-dir"
    link.symlink_to(real)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(link))
    with pytest.raises(ValueError, match="симлинк"):
        write_token(PAT_DUMMY)
