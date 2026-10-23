"""Файл session-токена — единственный источник авторизации (ADR-027: пять
`KTALK_*`-переменных и `.env` в cwd сняты как источники значения целиком).

Зачем файл вообще нужен. Session-токен протухает и обновляется руками; окружение
для этого — плохой носитель: экспорт в `.zshrc` не доходит до MCP-сервера,
запущенного Claude Code, а `.env` привязан к рабочей директории. Файл лежит в
одном месте, переживает перезапуск обоих процессов и обновляется одной командой.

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

# Наблюдаемый формат session-токена — одно слово из букв и цифр (боевой токен
# 2026-08-21: 20 символов; прецедент mainpart проверяет `^[A-Za-z0-9]{16,40}$`,
# см. research/mainpart-ktalk-mcp.md §«Авторизация», п.2). Верхняя граница поднята
# до 64 с запасом: узкая граница отвергла бы валидный токен, широкая — пропускает
# ровно то, что и должна отвергать (пути, JSON, куски команд из устаревшего буфера).
_TOKEN_RE = re.compile(r"^[A-Za-z0-9]{16,64}$")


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
    / `bad_content`; её читает совет диагностики (`status_payload`, ADR-028 §2-3).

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
    if not _TOKEN_RE.match(token):
        return None, mode, "bad_content"
    return token, mode, None


def file_mode() -> str | None:
    """Права файла как `0600` — для диагностики. `None`, если файла нет."""
    return _verdict()[1]


def read_token() -> str | None:
    """Значение токена или `None` — если файла нет, он нечитаем, пуст, его
    содержимое не по форме токена или (везде, кроме родной Windows) его права
    шире `0600`. Ни одна из этих причин не является ошибкой: вызывающая
    сторона просто переходит к следующему источнику (или к отказу конфигурации)."""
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
    if cause == "bad_content":
        return (
            "содержимое не похоже на токен (одно слово из букв и цифр, "
            "16-64 символа); запишите заново: ktalk token set -"
        )
    return "запишите токен: ktalk token set -"


def status_payload() -> dict:
    """Путь/права/пригодность/причина одним словарём — единственная точка сборки,
    которую переиспользуют `cli_token.py::_cmd_status` и `cli_doctor.py`
    (ADR-026 spec §2: значение совпадает буквальным переиспользованием кода, не
    соглашением между двумя независимо написанными местами). `cause`/`advice` —
    пара (причина × платформа) из ADR-028 §3."""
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
    """Пишет токен с правами `0600` в каталоге `0700` и возвращает путь.

    `os.replace` поверх временного файла: параллельно читающий процесс видит либо
    старый токен целиком, либо новый целиком, но никогда полупустой файл. Права
    выставляются до переименования — окна, в котором секрет лежит доступным всем,
    не существует.
    """
    token = value.strip()
    if not token:
        raise ValueError("Пустой токен: записывать нечего.")
    if not _TOKEN_RE.match(token):
        # Значение в текст ошибки не попадает: буфер обмена мог содержать чужой
        # секрет. Названы только длина и правило — этого хватает, чтобы понять,
        # что скопировано не то (находка живой проверки 2026-08-21).
        raise ValueError(
            f"Значение длиной {len(token)} символ(ов) не похоже на токен: "
            "ожидается одно слово из букв и цифр, 16-64 символа. "
            "Проверьте, что в буфере результат `copy(JSON.parse(localStorage.session).data.token)`."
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
