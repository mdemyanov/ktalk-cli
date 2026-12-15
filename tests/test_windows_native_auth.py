"""Платформенная полнота авторизации на родной Windows (ktalk-mcp-mls.13, qa-001).

Контракт: FR-49…FR-53, NFR-25, NFR-26
(`content/30-requirements/2026-10-23-windows-native-auth.md`) и ADR-028
(`content/00-project/adr/ADR-028-native-windows-authorization-platform-policy.md`).
На POSIX все сегодняшние гарантии сохраняются бит-в-бит: барьер `0600` при чтении,
отказ по симлинку до записи (файл и родитель, оба пути записи), итоговые права
`0600`/`0700`/`0644`, набор флагов `open_temp_exclusive`. На родной Windows запись
токена и адреса стенда доходит до конца, вердикт пригодности не опирается на условие,
которое платформа не может выполнить (POSIX-битовая маска), а совет диагностики
исполним на породившей его платформе: chmod-совет печатается только для пары
«POSIX × права шире `0600`». Пригодность на обеих платформах означает корректную
форму значения, а не любое содержимое файла.

Ось платформы — параметр теста (NFR-26): `os.name` и/или отсутствие атрибута
`os.O_NOFOLLOW` через monkeypatch; живая Windows-машина не нужна, обе ветки
исполняются POSIX-раннером CI, и поломка платформенной ветки роняет параметр
своей платформы. Привязка тестов к сценариям и раскладка красного/зелёного —
`content/40-architecture/at-design-windows-native-auth.md`.
"""

from __future__ import annotations

import os
import pathlib
import stat
from pathlib import Path

import pytest

# ADR-029 (FR-1): PAT-форма `talkusr.` + 16-60 букв/цифр; синтетическая фикстура.
TOKEN = "talkusr.HandwrittenTokenValue01"
JUNK = "junk from stale clipboard {json} 12345"  # форме токена не соответствует
TMP_SUFFIX = ".tmp"


def _platform_axis(monkeypatch, name: str) -> None:
    """Ось платформы для вердикта/совета: `os.name` плюс пришпиливание `Path` к
    POSIX-классу. Диспетчер `Path.__new__` читает живой `os.name`, и без
    пришпиливания nt-ось роняет тест на `NotImplementedError` stdlib при
    конструировании пути раньше контракта (та же причина, что у `_native_windows`;
    NFR-26: обе ветки исполняет POSIX-раннер)."""
    monkeypatch.setattr(os, "name", name)
    real_new = pathlib.Path.__new__

    def _posix_new(cls, *args, **kwargs):
        if cls is pathlib.Path:
            cls = pathlib.PosixPath
        return real_new(cls, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "__new__", _posix_new)


def _native_windows(monkeypatch) -> None:
    """Ось «родная Windows» на POSIX-раннере: `os.name == "nt"` и атрибут
    `O_NOFOLLOW` снят — нативный Python на Windows этого атрибута не имеет.

    `pathlib.Path` при этом пришпиливается к POSIX-классу: диспетчер `Path.__new__`
    читает `os.name` в момент вызова, и без пришпиливания сама stdlib отказалась бы
    инстанцировать `WindowsPath` на POSIX-хосте (`NotImplementedError`) при любом
    конструировании пути внутри окна патча. Раннер остаётся POSIX — подменяется
    только ось платформы, которую читает код пакета; результат `stat` не подменяется
    (chmod `0o666` на раннере — то же, что нативный `stat` сообщает на Windows)."""
    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.delattr(os, "O_NOFOLLOW", raising=False)
    real_new = pathlib.Path.__new__

    def _posix_new(cls, *args, **kwargs):
        if cls is pathlib.Path:
            cls = pathlib.PosixPath
        return real_new(cls, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "__new__", _posix_new)


def _handwritten_token(content: str, mode: int) -> Path:
    """Файл токена, созданный вручную, минуя `write_token`. Права `0o666` — то,
    что нативный `stat` на Windows сообщает для любого обычного файла."""
    root = Path(os.environ["XDG_CONFIG_HOME"]) / "ktalk-mcp"
    root.mkdir(parents=True, exist_ok=True)
    path = root / "token"
    path.write_text(content, encoding="utf-8")
    path.chmod(mode)
    return path


def _write_or_contract_assert(call, ac_id: str, summary: str):
    """Отказ `AttributeError` на оси nt оборачивается в assert с формулировкой
    контракта: стаб обязан отказываться утверждением, а не чужим исключением."""
    try:
        return call()
    except AttributeError as exc:
        raise AssertionError(f"{ac_id} — {summary}") from exc


# --- FR-49: `ktalk config set base-url` на родной Windows -------------------------


def test_ac_fr49_1_base_url_write_succeeds_on_native_windows(tmp_path, monkeypatch):
    _native_windows(monkeypatch)
    from ktalk_cli.talk_config import read_base_url, write_base_url

    _write_or_contract_assert(
        lambda: write_base_url("https://stand.example"),
        "AC-FR49-1",
        "запись адреса стенда доходит до конца на платформе, где атрибута "
        "O_NOFOLLOW нет: флаги строятся getattr-ом, значение записано и читается "
        "обратно",
    )
    assert read_base_url() == "https://stand.example"


def test_ac_fr49_2_base_url_rewrite_on_native_windows_replaces_value_wholesale(
    tmp_path, monkeypatch
):
    _native_windows(monkeypatch)
    from ktalk_cli.talk_config import config_path, read_base_url, write_base_url

    def _write():
        write_base_url("https://old-stand.example")
        return write_base_url("https://new-stand.example")

    _write_or_contract_assert(
        _write,
        "AC-FR49-2",
        "повторная запись адреса на родной Windows доходит до конца: прежнее "
        "значение заменяется целиком",
    )
    assert read_base_url() == "https://new-stand.example"
    raw = config_path().read_text(encoding="utf-8")
    assert "old-stand" not in raw, "прежнего значения нет ни целиком, ни хвостом"
    assert not config_path().with_name("config.toml" + TMP_SUFFIX).exists()


@pytest.mark.parametrize(
    "bad_url",
    [
        "ftp://stand.example",  # схема не http(s)
        "not-a-url",  # не абсолютный адрес
        "https://ok.example\x1b[31m",  # control-символ
    ],
    ids=["ftp-scheme", "not-absolute", "control-char"],
)
def test_ac_fr49_3_url_form_validation_identical_on_native_windows(
    bad_url, tmp_path, monkeypatch
):
    _native_windows(monkeypatch)
    from ktalk_cli.talk_config import config_path, write_base_url

    with pytest.raises(ValueError):
        write_base_url(bad_url)
    assert not config_path().exists(), "отказ формы не оставляет файла"
    assert not config_path().with_name("config.toml" + TMP_SUFFIX).exists(), (
        "отказ формы не оставляет промежуточного файла"
    )


def test_ac_fr49_4_open_temp_exclusive_without_o_nofollow_attribute_does_not_raise(
    tmp_path, monkeypatch
):
    _native_windows(monkeypatch)
    from ktalk_cli.fs_guard import open_temp_exclusive

    target = tmp_path / "probe.tmp"
    try:
        fd = open_temp_exclusive(target, 0o600)
    except AttributeError as exc:
        raise AssertionError(
            "AC-FR49-4 — флаги open_temp_exclusive строятся выражением "
            'getattr(os, "O_NOFOLLOW", 0): на платформе без атрибута открытие '
            "промежуточного файла не падает AttributeError"
        ) from exc
    os.close(fd)
    assert target.is_file()


# --- FR-50: `ktalk token set -` на родной Windows ---------------------------------


@pytest.mark.parametrize(
    "value", ["talkusr." + "a" * 16, "talkusr." + "a" * 60], ids=["min-tail-16", "max-tail-60"]
)
def test_ac_fr50_1_token_write_succeeds_on_native_windows(value, tmp_path, monkeypatch):
    _native_windows(monkeypatch)
    from ktalk_cli.token_file import token_path, write_token

    _write_or_contract_assert(
        lambda: write_token(value),
        "AC-FR50-1",
        "запись токена командой доходит до конца на платформе, где атрибута "
        "O_NOFOLLOW нет: файл записан целиком",
    )
    assert token_path().is_file()


@pytest.mark.parametrize(
    "bad_token",
    ["a" * 15, "a" * 65, "abc def ghi jkl", "левый-буфер-обмена-42"],
    ids=["short-15", "long-65", "spaces", "foreign-chars"],
)
def test_ac_fr50_2_token_form_validation_identical_on_native_windows(
    bad_token, tmp_path, monkeypatch
):
    _native_windows(monkeypatch)
    from ktalk_cli.token_file import token_path, write_token

    with pytest.raises(ValueError):
        write_token(bad_token)
    assert not token_path().exists(), "отказ формы не оставляет файла"
    assert not token_path().with_name("token" + TMP_SUFFIX).exists(), (
        "отказ формы не оставляет промежуточного файла"
    )


def test_ac_fr50_3_written_token_resolves_as_credential_on_native_windows(
    tmp_path, monkeypatch
):
    _native_windows(monkeypatch)
    from ktalk_cli.token_file import read_token, status_payload, write_token

    _write_or_contract_assert(
        lambda: write_token(TOKEN),
        "AC-FR50-3",
        "токен, записанный командой на родной Windows, пригоден той же установке "
        "без ручной починки",
    )
    assert read_token() == TOKEN, "записанное значение используется как credential"
    assert status_payload()["usable"] is True


# --- FR-51: вердикт пригодности рукописного файла ---------------------------------


def test_ac_fr51_1_handwritten_token_file_usable_on_native_windows(monkeypatch):
    _platform_axis(monkeypatch, "nt")
    _handwritten_token(TOKEN, 0o666)
    from ktalk_cli.token_file import read_token, status_payload

    payload = status_payload()
    assert payload["usable"] is True, (
        "AC-FR51-1 — вердикт пригодности на родной Windows не опирается на "
        "POSIX-битовую маску, которую файл там не может нести: рукописный файл "
        "с корректным содержимым пригоден"
    )
    assert read_token() == TOKEN


@pytest.mark.parametrize("mode", [0o644, 0o604, 0o666], ids=["0644", "0604", "0666"])
def test_ac_fr51_2_posix_wide_mode_handwritten_still_unusable(mode, monkeypatch):
    monkeypatch.setattr(os, "name", "posix")
    _handwritten_token(TOKEN, mode)
    from ktalk_cli.token_file import read_token, status_payload

    assert read_token() is None, (
        "AC-FR51-2 — на POSIX права шире 0600 читаются как «файла нет»: "
        "fail-closed барьер сохранён"
    )
    assert status_payload()["usable"] is False


@pytest.mark.parametrize(
    ("platform", "mode"),
    [("posix", 0o600), ("nt", 0o666)],
    ids=["posix-0600", "nt-0666"],
)
def test_ac_fr51_3_nontoken_content_unusable_on_both_platforms(platform, mode, monkeypatch):
    _platform_axis(monkeypatch, platform)
    _handwritten_token(JUNK, mode)
    from ktalk_cli.token_file import read_token, status_payload

    assert read_token() is None, (
        "AC-FR51-3 — пригодность означает корректную форму значения, а не любое "
        "содержимое: файл с содержимым не по формату токена не пригоден"
    )
    assert status_payload()["usable"] is False


@pytest.mark.parametrize(
    ("platform", "mode", "usable"),
    [
        ("nt", 0o666, True),
        ("nt", 0o400, True),
        ("posix", 0o666, False),
        ("posix", 0o600, True),
    ],
    ids=["nt-0666", "nt-0400", "posix-0666", "posix-0600-bound"],
)
def test_ac_fr51_4_read_token_platform_matrix_same_file(platform, mode, usable, monkeypatch):
    """Матрица «тот же файл × платформа»: поломка платформенной ветки вердикта
    роняет параметр своей платформы (NFR-26 AC2), обе ветки исполняются одним
    POSIX-раннером (NFR-26 AC1)."""
    _platform_axis(monkeypatch, platform)
    _handwritten_token(TOKEN, mode)
    from ktalk_cli.token_file import read_token

    token = read_token()
    if usable:
        assert token == TOKEN, (
            "AC-FR51-4 — на родной Windows барьер 0600 не применяется: "
            "рукописный файл с корректным содержимым пригоден при любой маске"
        )
    else:
        assert token is None, (
            "AC-FR51-4 — на POSIX барьер 0600 сохранён: права шире 0600 — "
            "«файла нет»"
        )


# --- FR-52: POSIX-поведение не меняется -------------------------------------------


def test_ac_fr52_2_posix_symlink_on_token_path_refused_unchanged(tmp_path, monkeypatch):
    monkeypatch.setattr(os, "name", "posix")
    from ktalk_cli.token_file import token_path, write_token

    target_dir = Path(os.environ["XDG_CONFIG_HOME"]) / "ktalk-mcp"
    target_dir.mkdir(parents=True)
    outside = tmp_path / "outside-token"
    os.symlink(outside, token_path())

    with pytest.raises(ValueError):
        write_token(TOKEN)

    assert token_path().is_symlink(), "отказ случился до записи: симлинк на месте"
    assert not outside.exists(), "по симлинку ничего не записано"
    assert not token_path().with_name("token" + TMP_SUFFIX).exists()


def test_ac_fr52_3_posix_symlink_on_token_parent_refused_unchanged(tmp_path, monkeypatch):
    monkeypatch.setattr(os, "name", "posix")
    from ktalk_cli.token_file import write_token

    xdg = Path(os.environ["XDG_CONFIG_HOME"])
    xdg.mkdir(parents=True, exist_ok=True)
    outside = tmp_path / "outside-token-dir"
    outside.mkdir()
    target_dir = xdg / "ktalk-mcp"
    os.symlink(outside, target_dir)

    with pytest.raises(ValueError):
        write_token(TOKEN)

    assert target_dir.is_symlink(), "отказ случился до записи: симлинк родителя на месте"
    assert list(outside.iterdir()) == [], "внутрь чужого каталога ничего не записано"


def test_ac_fr52_4_posix_symlink_on_config_path_refused_unchanged(tmp_path, monkeypatch):
    monkeypatch.setattr(os, "name", "posix")
    from ktalk_cli.talk_config import config_path, write_base_url

    target_dir = Path(os.environ["XDG_CONFIG_HOME"]) / "ktalk-mcp"
    target_dir.mkdir(parents=True)
    outside = tmp_path / "outside-config.toml"
    os.symlink(outside, config_path())

    with pytest.raises(ValueError):
        write_base_url("https://stand.example")

    assert config_path().is_symlink(), "отказ случился до записи: симлинк на месте"
    assert not outside.exists(), "по симлинку ничего не записано"
    assert not config_path().with_name("config.toml" + TMP_SUFFIX).exists()


def test_ac_fr52_5_posix_symlink_on_config_parent_refused_unchanged(tmp_path, monkeypatch):
    monkeypatch.setattr(os, "name", "posix")
    from ktalk_cli.talk_config import write_base_url

    xdg = Path(os.environ["XDG_CONFIG_HOME"])
    xdg.mkdir(parents=True, exist_ok=True)
    outside = tmp_path / "outside-config-dir"
    outside.mkdir()
    target_dir = xdg / "ktalk-mcp"
    os.symlink(outside, target_dir)

    with pytest.raises(ValueError):
        write_base_url("https://stand.example")

    assert target_dir.is_symlink(), "отказ случился до записи: симлинк родителя на месте"
    assert list(outside.iterdir()) == [], "внутрь чужого каталога ничего не записано"


def test_ac_fr52_6_posix_resulting_permissions_unchanged(monkeypatch):
    monkeypatch.setattr(os, "name", "posix")
    from ktalk_cli.token_file import write_token
    from ktalk_cli.talk_config import write_base_url

    token = write_token(TOKEN)
    assert stat.S_IMODE(token.stat().st_mode) == 0o600, "AC-FR52-4 — права файла токена после записи прежние"
    assert stat.S_IMODE(token.parent.stat().st_mode) == 0o700, "AC-FR52-4 — права каталога после записи прежние"

    config = write_base_url("https://stand.example")
    assert stat.S_IMODE(config.stat().st_mode) == 0o644, "AC-FR52-4 — права config.toml после записи прежние"
    assert stat.S_IMODE(config.parent.stat().st_mode) == 0o700


def test_ac_fr52_7_open_temp_exclusive_posix_flags_bit_identical(tmp_path, monkeypatch):
    """На POSIX `getattr(os, "O_NOFOLLOW", 0)` возвращает ту же константу:
    набор флагов открытого файла бит-в-бит прежний (Находка 7 не меняется)."""
    monkeypatch.setattr(os, "name", "posix")
    from ktalk_cli import fs_guard

    captured: dict = {}
    real_open = os.open

    def spy(path, flags, *args, **kwargs):
        captured["flags"] = flags
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", spy)
    fd = fs_guard.open_temp_exclusive(tmp_path / "probe.tmp", 0o600)
    os.close(fd)

    expected = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    assert captured["flags"] == expected, (
        "AC-FR52-5 — на POSIX набор флагов open_temp_exclusive бит-в-бит прежний: "
        "O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW"
    )


def test_ac_fr52_8_barrier_skips_only_for_nt_not_any_nonposix_name(monkeypatch):
    monkeypatch.setattr(os, "name", "sunos")
    _handwritten_token(TOKEN, 0o666)
    from ktalk_cli.token_file import read_token

    assert read_token() is None, (
        "AC-FR52-6 — исключение из барьера 0600 ровно для os.name == \"nt\": "
        "на любой платформе с выразимыми POSIX-битами барьер остаётся fail-closed"
    )


# --- FR-53: совет диагностики исполним на породившей его платформе ----------------


def test_ac_fr53_1_no_chmod_advice_on_native_windows(monkeypatch, capsys):
    _platform_axis(monkeypatch, "nt")
    _handwritten_token("", 0o600)  # пустой файл — одна из причин «не пригоден»
    from ktalk_cli.cli import main
    from ktalk_cli.token_file import status_payload

    assert status_payload()["usable"] is False, "фикстура: файл в состоянии «не пригоден»"
    assert main(["token", "status"]) == 0
    out = capsys.readouterr().out
    # Ищем именно совет «chmod 600», а не подстроку chmod: имя tmp-каталога
    # pytest (`..._no_chmod_advice0`) печатается в пути файла и содержит «chmod».
    assert "chmod 600" not in out, (
        "AC-FR53-1 — на родной Windows совет «почините: chmod 600» не печатается: "
        "на этой платформе он не может изменить исход"
    )


def test_ac_fr53_2_posix_wide_mode_chmod_advice_remains_and_is_executable(
    monkeypatch, capsys
):
    monkeypatch.setattr(os, "name", "posix")
    _handwritten_token(TOKEN, 0o644)
    from ktalk_cli.cli import main
    from ktalk_cli.token_file import status_payload

    assert status_payload()["usable"] is False, "фикстура: файл в состоянии «не пригоден»"
    assert main(["token", "status"]) == 0
    out = capsys.readouterr().out
    assert "chmod" in out, (
        "AC-FR53-2 — на POSIX для причины «права шире 0600» прежний chmod-совет "
        "печатается"
    )
    _handwritten_token(TOKEN, 0o600)  # исполнение напечатанного совета
    assert status_payload()["usable"] is True, (
        "исполнение совета на той же машине ведёт к вердикту «пригоден»"
    )


_CAUSES = {
    "posix-empty": ("", 0o600),
    "posix-bad-content": (JUNK, 0o600),
    "nt-empty": ("", 0o666),
    "nt-bad-content": (JUNK, 0o666),
}


@pytest.mark.parametrize("cause", sorted(_CAUSES))
def test_ac_fr53_3_advice_names_cause_and_working_cure_for_other_causes(
    cause, monkeypatch, capsys
):
    """Матрица (платформа × причина): chmod-совет — только пара «POSIX × права
    шире 0600» (отдельный тест выше); остальные причины разводятся по
    отдельности, и совет называет рабочий способ записать токен заново."""
    platform = "nt" if cause.startswith("nt-") else "posix"
    _platform_axis(monkeypatch, platform)
    content, mode = _CAUSES[cause]
    _handwritten_token(content, mode)
    from ktalk_cli.cli import main
    from ktalk_cli.token_file import status_payload

    assert status_payload()["usable"] is False, "фикстура: причина «не пригоден» воспроизведена"
    assert main(["token", "status"]) == 0
    out = capsys.readouterr().out
    assert "chmod" not in out, (
        "AC-FR53-3 — chmod-совет печатается только для пары (POSIX, права шире "
        "0600); для остальных причин он либо неисполним, либо не о той причине"
    )
    assert "token set" in out, (
        "AC-FR53-3 — совет называет причину и рабочий способ записать токен "
        "заново: `ktalk token set -`"
    )


# --- NFR-25: модель угроз не ослабляется ------------------------------------------


def test_ac_nfr25_2_nt_write_applies_no_permission_loosening(tmp_path, monkeypatch):
    _native_windows(monkeypatch)
    from ktalk_cli.token_file import write_token

    path = _write_or_contract_assert(
        lambda: write_token(TOKEN),
        "AC-NFR25-2",
        "запись на родной Windows доходит до конца, и инструмент сам не открывает "
        "файл группе/другим: платформенная ветка не канал послабления",
    )
    assert stat.S_IMODE(path.stat().st_mode) & 0o077 == 0, (
        "AC-NFR25-2 — биты group/other у файла токена не открыты записью"
    )
    assert stat.S_IMODE(path.parent.stat().st_mode) & 0o077 == 0, (
        "AC-NFR25-2 — биты group/other у каталога не открыты записью"
    )
