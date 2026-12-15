"""Файл токена — единственный источник авторизации (ADR-027: пять `KTALK_*`-
переменных и `.env` в cwd сняты как источники значения целиком; ADR-029: значение —
персональный токен доступа, PAT).

Зачем файл вообще нужен. Браузерная сессия протухает, а PAT долгоживущ, но его
значение показывается один раз при выпуске; окружение для этого — плохой носитель:
экспорт в `.zshrc` не доходит до MCP-сервера, запущенного Claude Code, а `.env`
привязан к рабочей директории. Файл лежит в одном месте, переживает перезапуск
обоих процессов и обновляется одной командой.

Каталог `ktalk-mcp/`, не `ktalk/`: в `ktalk/` живёт санкция на запись (ADR-016),
у неё другой жизненный цикл и другой владелец решения. Рядом, в том же каталоге,
лежит машинный `config.toml` оператора (`talk_config.py`).

Права шире `0600` читаются как «файла нет» — тот же fail-closed барьер, что у
санкции записи (SEC-006). Это защита не от владельца учётной записи, а от другого
пользователя машины, которому файл стал доступен. Барьер применяется только там,
где POSIX-битам есть смысл (`os.name != "nt"`, ADR-028 §2): нативный `stat` на
Windows сообщает `0o666` для любого обычного файла, барьер отвергал бы там каждый
рукописный файл независимо от содержимого; границей защиты на этой платформе
служит изоляция профиля пользователя, и инструмент не посылает файлу явного
послабления. На обеих платформах пригодность означает корректную форму значения
(`_TOKEN_RE`), а не любое непустое содержимое (FR-51).
"""

from __future__ import annotations

import os
import re
import stat
from pathlib import Path

from ktalk_cli.fs_guard import open_temp_exclusive, refuse_symlinked_parent

# Принимаемая форма PAT (ADR-029 Д2.1 дословно): префикс `talkusr.` входит в
# значение целиком (без префикса сервер отвечает 401). Боевой ключ пилота
# 2026-12-14 — 40 символов суммарно (8 префикс + 32 хвост), границы 16/60
# покрывают с запасом; границы не выводятся заново — это решение D2.1.
_TOKEN_RE = re.compile(r"^talkusr\.[A-Za-z0-9]{16,60}$")
# Отставная форма session-токена — одно слово из букв и цифр, без точки
# (наблюдаемый формат снятого режима; прецедент mainpart проверяет
# `^[A-Za-z0-9]{16,40}$`, см. research/mainpart-ktalk-mcp.md §«Авторизация», п.2).
# Множества форм дизъюнктны: PAT-форма содержит точку, отставной класс точки не
# допускает — классификация значения никогда не двусмысленна (инвариант Д2).
_RETIRED_TOKEN_RE = re.compile(r"^[A-Za-z0-9]{16,64}$")


def token_path() -> Path:
    """`$XDG_CONFIG_HOME/ktalk-mcp/token` > `~/.config/ktalk-mcp/token`.

    ADR-027: ветка `KTALK_TOKEN_FILE` снята — расположение файла токена не
    переопределяется переменной пакета, остаётся только XDG-конвенция."""
    xdg_config_home = os.environ.get("XDG_CONFIG_HOME") or None
    root = Path(xdg_config_home) if xdg_config_home else Path.home() / ".config"
    return root / "ktalk-mcp" / "token"


def _verdict() -> tuple[str | None, str | None, str | None]:
    """Вердикт одним проходом: `(токен, права, причина отказа)`. Права — строка
    вида `0600` для диагностики, `None`, если файла нет. Причина — `None` для
    пригодного файла, иначе `not_present` / `wide_mode` / `unreadable` / `empty`
    / `retired_session_form` / `bad_content`; её читает совет диагностики
    (`status_payload`, ADR-028 §2-3, ADR-029 Д2).

    Значение отставной session-формы — отдельная причина `retired_session_form`
    с `usable=False`: подавать его как пригодный PAT нельзя, сервер ответил бы
    401 на первом же запросе (Д2). Порядок проверок форм не влияет на вердикт —
    множества дизъюнктны.

    Платформенная развилка читает `os.name` в момент вызова, а не на импорте:
    ось тестов (NFR-26) подменяет атрибут в окне вызова."""
    path = token_path()
    try:
        st_mode = stat.S_IMODE(path.stat().st_mode)
    except OSError:
        return None, None, "not_present"
    mode = format(st_mode, "04o")
    if os.name != "nt" and st_mode & 0o077:
        return None, mode, "wide_mode"
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, ValueError, UnicodeDecodeError):
        return None, mode, "unreadable"
    token = raw.strip()
    if not token:
        return None, mode, "empty"
    if _TOKEN_RE.match(token):
        return token, mode, None
    if _RETIRED_TOKEN_RE.match(token):
        return None, mode, "retired_session_form"
    return None, mode, "bad_content"


def file_mode() -> str | None:
    """Права файла как `0600` — для диагностики. `None`, если файла нет."""
    return _verdict()[1]


def read_token() -> str | None:
    """Значение PAT или `None` — если файла нет, он нечитаем, пуст, его
    содержимое не по форме PAT (в том числе отставная session-форма) или (везде,
    кроме родной Windows) его права шире `0600`. Ни одна из этих причин не
    является ошибкой: вызывающая сторона просто переходит к следующему источнику
    (или к отказу конфигурации)."""
    return _verdict()[0]


def _remediation_advice(cause: str | None) -> str | None:
    """Совет для причины «не пригоден» — пара (причина × платформа), собирается
    здесь же, чтобы `cli_token` и `doctor` печатали одно и то же (ADR-026,
    ADR-028 §3): chmod-совет существует только там, где POSIX-биты выразимы, и
    только для причины «права шире» — на родной Windows он невыполним и не
    печатается."""
    if cause is None:
        return None
    if cause == "wide_mode" and os.name != "nt":
        return f"права шире 0600; почините: chmod 600 {token_path()}"
    if cause == "empty":
        return "файл пуст; запишите токен заново: ktalk token set -"
    if cause == "retired_session_form":
        return (
            "в файле значение отставной session-формы (без префикса talkusr.) — "
            "как PAT оно не пригодно, сервер ответил бы 401 на первом запросе. "
            "Выпустите персональный токен доступа: Настройки Толка → раздел "
            "«API ключи» → «Выпустить ключ», затем ktalk token set -"
        )
    if cause == "bad_content":
        return (
            "содержимое не похоже на токен доступа (одно значение вида "
            "talkusr.<16-60 букв и цифр>); запишите заново: ktalk token set -"
        )
    return "запишите токен: ktalk token set -"


def status_payload() -> dict:
    """Путь/права/пригодность/причина одним словарём — единственная точка сборки,
    которую переиспользуют `cli_token.py::_cmd_status` и `cli_doctor.py`
    (ADR-026 spec §2: значение совпадает буквальным переиспользованием кода, не
    соглашением между двумя независимо написанными местами). `cause`/`advice` —
    пара (причина × платформа) из ADR-028 §3; причина `retired_session_form` —
    ADR-029 Д2."""
    token, mode, cause = _verdict()
    return {
        "path": str(token_path()),
        "present": mode is not None,
        "mode": mode,
        "usable": token is not None,
        "cause": cause,
        "advice": _remediation_advice(cause),
    }


def write_token(value: str) -> Path:
    """Пишет PAT с правами `0600` в каталоге `0700` и возвращает путь.

    Принимается только PAT-форма `talkusr.<16-60 букв и цифр>` (Д2). Значение
    отставной session-формы (одно слово букв/цифр без точки) отвергается
    отдельным текстом: оно не пригодно как PAT, и подавать его нельзя. Прочие
    не-по-форме значения отвергаются текстом «длина + правило»; значение в текст
    ошибки не попадает: буфер обмена мог содержать чужой секрет (находка живой
    проверки 2026-08-21).

    `os.replace` поверх временного файла: параллельно читающий процесс видит либо
    старый токен целиком, либо новый целиком, но никогда полупустой файл. Права
    выставляются до переименования — окна, в котором секрет лежит доступным всем,
    не существует.
    """
    token = value.strip()
    if not token:
        raise ValueError("Пустой токен: записывать нечего.")
    if _RETIRED_TOKEN_RE.match(token):
        # Отставная форма — не «не по форме», а отдельный диагноз: значение
        # выглядит как снятый session-токен и не пригодно как PAT (Д2).
        raise ValueError(
            f"Значение длиной {len(token)} символ(ов) — отставная форма "
            "session-токена (одно слово букв и цифр, без префикса talkusr.), "
            "как персональный токен доступа оно не пригодно. Выпустите PAT: "
            "Настройки Толка → раздел «API ключи» → «Выпустить ключ», "
            "затем `ktalk token set -`."
        )
    if not _TOKEN_RE.match(token):
        # Значение в текст ошибки не попадает: буфер обмена мог содержать чужой
        # секрет. Названы только длина и правило и путь выпуска ключа — этого
        # хватает, чтобы понять, что скопировано не то (находка живой проверки
        # 2026-08-21; подсказка localStorage.session заменена выпуском PAT — Д2).
        raise ValueError(
            f"Значение длиной {len(token)} символ(ов) не похоже на токен доступа: "
            "ожидается `talkusr.` и 16-60 букв/цифр следом. "
            "Проверьте, что скопировано значение ключа целиком (Настройки Толка → "
            "раздел «API ключи» → «Выпустить ключ» — значение показывается один раз)."
        )

    path = token_path()
    refuse_symlinked_parent(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.parent.chmod(0o700)

    tmp = path.with_name(path.name + ".tmp")
    fd = open_temp_exclusive(tmp, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(token)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    os.replace(tmp, path)
    path.chmod(0o600)
    return path
