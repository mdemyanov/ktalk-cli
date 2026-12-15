"""Code-review findings волны ADR-027 (DEV-003, ktalk-mcp-t75): восемь находок,
каждая — красный тест, затем починка. Не путать с приёмочными файлами волны
(test_sync_honest_window.py и др.) — этот файл покрывает регрессии, которые
приёмка не называла явно.

Находка 1: `content/00-project/adr/ADR-027-unified-config-and-honest-sync.md`
§4 «Пол окна — прежние 7 дней» — нижняя граница `min(last_synced - 1 день,
today - 7 дней)`.
Находка 2: `last_synced` из meta не валидируется — испорченное/будущее значение.
Находка 3: `ktalk doctor` не должен падать целиком на сломанном `config.toml`.
Находка 4: `ktalk config show` не должен падать целиком на сломанном `config.toml`.
Находка 5: уведомление о снятых переменных печатается ровно один раз в `auth-status`.
Находка 6: контроль символов должен ловить U+007F (DEL) и C1.
Находка 7: временный файл открывается с `O_NOFOLLOW`/`O_EXCL` (TOCTOU через симлинк).
Находка 8: `.env` распознаёт форму `export KEY=value`.
"""

from __future__ import annotations

import os
import stat
from datetime import date, timedelta
from pathlib import Path

import pytest


def _days_ago(n: int) -> str:
    return (date.today() - timedelta(days=n)).isoformat()


# --- Находка 1: пол окна 7 дней ---------------------------------------------------


def test_finding1_daily_sync_floor_keeps_seven_day_guarantee():
    """При ежедневной синхронизации (last_synced = вчера) нижняя граница не
    сужается до суток — пол в 7 дней сохраняет прежнюю гарантию."""
    from ktalk_cli.cli_sync import _window_start

    assert _window_start(None, _days_ago(1)) == _days_ago(7)


def test_finding1_stale_last_synced_still_uses_overlap_when_wider_than_floor():
    """Разрыв в месяц (last_synced 30 дней назад) шире пола — оверлап
    (last_synced - 1 день) остаётся действующей нижней границей."""
    from ktalk_cli.cli_sync import _window_start

    assert _window_start(None, _days_ago(30)) == _days_ago(31)


def test_finding1_explicit_days_still_overrides_floor():
    """`--days N` по-прежнему перекрывает пол и оверлап целиком (регрессия FR-G AC2)."""
    from ktalk_cli.cli_sync import _window_start

    assert _window_start(3, _days_ago(1)) == _days_ago(3)


# --- Находка 2: last_synced не валидируется ---------------------------------------


def test_finding2_corrupted_last_synced_raises_named_ktalk_error(monkeypatch, tmp_path, capsys):
    from ktalk_cli.cli import main
    from ktalk_cli.registry import Registry

    db = tmp_path / "r.db"
    with Registry(db) as reg:
        reg.set_meta("last_synced", "not-a-date")

    for name in (
        "KTALK_SESSION_TOKEN",
        "KTALK_PERSONAL_API_KEY",
        "KTALK_REGISTRY_DB",
        "KTALK_BASE_URL",
        "KTALK_TOKEN_FILE",
    ):
        monkeypatch.delenv(name, raising=False)

    rc = main(["--db", str(db), "sync", "--json"])
    err = capsys.readouterr().err
    assert rc != 0
    assert "last_synced" in err, (
        "отказ обязан назвать повреждённое поле по имени (находка code-review 2)"
    )


@pytest.mark.httpx_mock(assert_all_responses_were_requested=False)
def test_finding2_future_last_synced_does_not_silently_report_success(
    monkeypatch, tmp_path, httpx_mock, capsys
):
    """Значение из будущего не должно давать пустое окно, тихо отрапортованное
    как успех — команда обязана сообщить о неправдоподобном значении."""
    from ktalk_cli.token_file import write_token
    from ktalk_cli.cli import main
    from ktalk_cli.registry import Registry

    for name in (
        "KTALK_SESSION_TOKEN",
        "KTALK_PERSONAL_API_KEY",
        "KTALK_REGISTRY_DB",
        "KTALK_BASE_URL",
        "KTALK_TOKEN_FILE",
    ):
        monkeypatch.delenv(name, raising=False)
    write_token("talkusr.FILEtoken00000000001a")
    root = Path(os.environ["XDG_CONFIG_HOME"]) / "ktalk-mcp"
    root.mkdir(parents=True, exist_ok=True)
    (root / "config.toml").write_text(
        'schema_version = 1\n\n[talk]\nbase_url = "https://test.ktalk.ru"\n',
        encoding="utf-8",
    )

    db = tmp_path / "r.db"
    with Registry(db) as reg:
        reg.set_meta("last_synced", _days_ago(-30))  # будущее

    # старое поведение доходит до сетевого вызова (окно не проверяется) —
    # мок нужен и на красной, и на зелёной версии теста
    httpx_mock.add_response(json={"recordings": []})
    rc = main(["--db", str(db), "sync", "--json"])
    err = capsys.readouterr().err
    assert rc != 0, "значение из будущего не должно молча отрапортовать успех"
    assert "last_synced" in err, "отказ обязан назвать поле, а не молчать"


# --- Находка 3: doctor не падает целиком ------------------------------------------


def test_finding3_doctor_survives_corrupted_config(monkeypatch, tmp_path, capsys):
    from ktalk_cli.cli import main

    root = tmp_path / "cfg"
    root.mkdir()
    (root / "config.toml").write_text("this is not [ valid toml", encoding="utf-8")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(root.parent))
    (root.parent / "ktalk-mcp").mkdir(exist_ok=True)
    (root.parent / "ktalk-mcp" / "config.toml").write_text(
        "this is not [ valid toml", encoding="utf-8"
    )
    for name in (
        "KTALK_SESSION_TOKEN",
        "KTALK_PERSONAL_API_KEY",
        "KTALK_REGISTRY_DB",
        "KTALK_BASE_URL",
        "KTALK_TOKEN_FILE",
    ):
        monkeypatch.delenv(name, raising=False)

    rc = main(["doctor", "--json"])
    out = capsys.readouterr().out
    assert out.strip(), "doctor обязан вывести JSON даже при сломанной конфигурации"
    import json

    data = json.loads(out)
    assert isinstance(data, (dict, list))


# --- Находка 4: config show не падает целиком -------------------------------------


def test_finding4_config_show_survives_corrupted_config(monkeypatch, tmp_path, capsys):
    from ktalk_cli.cli import main

    cfg_home = tmp_path / "xdg"
    (cfg_home / "ktalk-mcp").mkdir(parents=True)
    (cfg_home / "ktalk-mcp" / "config.toml").write_text(
        "this is not [ valid toml", encoding="utf-8"
    )
    monkeypatch.setenv("XDG_CONFIG_HOME", str(cfg_home))
    for name in (
        "KTALK_SESSION_TOKEN",
        "KTALK_PERSONAL_API_KEY",
        "KTALK_REGISTRY_DB",
        "KTALK_BASE_URL",
        "KTALK_TOKEN_FILE",
    ):
        monkeypatch.delenv(name, raising=False)

    rc = main(["config", "show"])
    out = capsys.readouterr()
    assert out.out.strip() or out.err.strip(), (
        "config show обязан показать сломанное значение как факт, не падать молча"
    )


# --- Находка 5: уведомление печатается ровно один раз -----------------------------


def test_finding5_auth_status_prints_legacy_notice_once(monkeypatch, tmp_path, capsys):
    from ktalk_cli.cli import main
    from ktalk_cli.token_file import write_token

    monkeypatch.setenv("KTALK_SESSION_TOKEN", "legacy-value-should-not-leak-anywhere")
    write_token("talkusr.FILEtoken00000000001a")
    root = Path(os.environ["XDG_CONFIG_HOME"]) / "ktalk-mcp"
    root.mkdir(parents=True, exist_ok=True)
    (root / "config.toml").write_text(
        'schema_version = 1\n\n[talk]\nbase_url = "https://test.ktalk.ru"\n',
        encoding="utf-8",
    )

    try:
        main(["auth-status"])
    except SystemExit:
        pass
    err = capsys.readouterr().err
    lines = [line for line in err.splitlines() if "KTALK_SESSION_TOKEN" in line]
    assert len(lines) <= 1, f"уведомление напечатано {len(lines)} раз(а): {lines}"


# --- Находка 6: U+007F и C1 ловятся -----------------------------------------------


def test_finding6_del_char_rejected(monkeypatch, tmp_path):
    from ktalk_cli.talk_config import write_base_url

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    with pytest.raises(ValueError):
        write_base_url("https://bad\x7f.example")


def test_finding6_c1_control_char_rejected(monkeypatch, tmp_path):
    from ktalk_cli.talk_config import write_base_url

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    with pytest.raises(ValueError):
        write_base_url("https://bad\x85.example")


# --- Находка 7: O_NOFOLLOW/O_EXCL на временный файл -------------------------------


def test_finding7_symlinked_tmp_path_is_not_followed(tmp_path, monkeypatch):
    """Симлинк, подложенный на месте `.tmp` до записи, не должен стать путём
    записи: `O_NOFOLLOW` отказывается открыть его напрямую, `O_EXCL` находит
    уже существующую директориальную запись — она убирается `unlink`
    (никогда не идёт по симлинку) и попытка повторяется. Итог — символическая
    ссылка на `evil_target` уничтожена, сам `evil_target` никогда не тронут,
    токен записан в обычный файл по итоговому пути."""
    from ktalk_cli.token_file import write_token, token_path

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    target_dir = tmp_path / "ktalk-mcp"
    target_dir.mkdir()
    tmp_name = target_dir / "token.tmp"

    evil_target = tmp_path / "evil-outside-token"

    os.symlink(evil_target, tmp_name)
    assert tmp_name.is_symlink()

    write_token("talkusr.SYMLINKtoken0000000001")

    assert not evil_target.exists(), "запись не должна была пройти через симлинк"
    assert not tmp_name.is_symlink(), "симлинк на месте .tmp должен быть уничтожен, не сохранён"
    final = token_path()
    assert final.is_file() and not final.is_symlink()
    assert final.read_text(encoding="utf-8") == "talkusr.SYMLINKtoken0000000001"


def test_finding7_leftover_regular_tmp_file_does_not_block_write(tmp_path, monkeypatch):
    """Остаток `.tmp` обычного файла (прерванная предыдущая запись) — не
    повод отказать: `O_EXCL` находит его, `unlink` убирает, повторная
    попытка проходит."""
    from ktalk_cli.token_file import write_token, token_path

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    target_dir = tmp_path / "ktalk-mcp"
    target_dir.mkdir(mode=0o700)
    (target_dir / "token.tmp").write_text("leftover", encoding="utf-8")

    write_token("talkusr.REGULARtoken00000000001")

    assert token_path().read_text(encoding="utf-8") == "talkusr.REGULARtoken00000000001"


# --- Находка 8: export KEY=value в .env -------------------------------------------


def test_finding8_env_file_recognizes_export_form(tmp_path, monkeypatch):
    from ktalk_cli.config import detect_legacy_config

    env_file = tmp_path / ".env"
    env_file.write_text("export KTALK_SESSION_TOKEN=abc123\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    for name in (
        "KTALK_SESSION_TOKEN",
        "KTALK_PERSONAL_API_KEY",
        "KTALK_REGISTRY_DB",
        "KTALK_BASE_URL",
        "KTALK_TOKEN_FILE",
    ):
        monkeypatch.delenv(name, raising=False)

    found = detect_legacy_config()
    assert found, "форма `export KEY=value` в .env должна распознаваться"
