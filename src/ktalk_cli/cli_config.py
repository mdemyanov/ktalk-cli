"""`ktalk config show|set` — конфигурация двух уровней (ADR-027 п.1).

Две независимые области под одним CLI-глаголом: машинная конфигурация
оператора (`config.toml` рядом с файлом токена — адрес стенда, статус файла
токена без значения) и конфигурация проекта-хозяина (`.ktalk.toml`,
`host_config.py`). Коллизия имени, не сущности: первый живёт на машине
оператора, второй — в проекте и типично коммитится.

Вынесено из `cli.py` ради гейта C13 по прецеденту `cli_doctor.py`/`cli_token.py`.
"""

from __future__ import annotations

import json
import sys

from ktalk_cli import talk_config, token_file
from ktalk_cli.config import KTalkConfigError, redact_secrets
from ktalk_cli.host_config import HostConfig, discover_host_config


def register_subparsers(sub) -> None:
    p_config = sub.add_parser(
        "config",
        help="Конфигурация: машинная оператора (config.toml) и проекта-хозяина (.ktalk.toml)",
    )
    config_sub = p_config.add_subparsers(dest="config_command")
    p_config_show = config_sub.add_parser("show", help="Показать резолвленную конфигурацию")
    p_config_show.add_argument("--json", action="store_true")
    p_config_set = config_sub.add_parser(
        "set", help="Записать машинную настройку оператора (config.toml, ADR-027)"
    )
    p_config_set.add_argument("key", choices=["base-url"])  # расширяемо без нового уровня
    p_config_set.add_argument("value")


def _print_json(data) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _host_config_to_dict(host_config: HostConfig | None) -> dict:
    if host_config is None:
        return {"registry": {}, "directories": {}, "routing": {}, "integrations": {}}
    return {
        "registry": host_config.registry,
        "directories": host_config.directories,
        "routing": host_config.routing,
        "integrations": host_config.integrations,
        # FR-48: `doctor` и `config show` называют один и тот же путь одним
        # значением (ADR-026 spec §2) — ключ появляется только когда конфиг
        # найден, отсутствие файла не путь, а нормальная ветка.
        "path": str(host_config.path),
    }


def _cmd_config_set(args) -> int:
    """`ktalk config set base-url <url>` — запись машинного `config.toml`
    оператора (ADR-027 п.1). Значение не секрет — печатается целиком; отказ
    валидации — до записи, файл не появляется."""
    try:
        path = talk_config.write_base_url(args.value)
    except ValueError as exc:
        print(redact_secrets(str(exc)), file=sys.stderr)
        return 1
    print(f"Записано: {path}")
    print(f"base_url = {args.value}")
    print("Проверка: ktalk auth-status")
    return 0


def cmd_config(_reg, args) -> int:
    config_command = getattr(args, "config_command", None)
    if config_command == "set":
        return _cmd_config_set(args)
    if config_command != "show":
        print("Неизвестная подкоманда config (доступно: show, set)", file=sys.stderr)
        return 2
    host_config = discover_host_config()
    data = _host_config_to_dict(host_config)
    # ADR-027 п.1: секция машинной конфигурации оператора (config.toml + файл
    # токена, значения токена нет ни в каком виде) — ведущая, ПЕРЕД секциями
    # .ktalk.toml; в --json — аддитивный ключ "talk" верхнего уровня (форма
    # обоснована как часть объявленного breaking change 4.0.0, ADR-027 п.6).
    # Находка code-review: `config show` обязана ПОКАЗАТЬ конфигурацию — на
    # сломанном/будущей схемы config.toml `read_base_url()` поднимает
    # `KTalkConfigError`; сломанное значение — тоже факт для показа, не повод
    # уронить всю команду (симметрично `cli_doctor.py::_workspace_item`).
    try:
        base_url = talk_config.read_base_url()
        base_url_error = None
    except KTalkConfigError as exc:
        base_url = None
        base_url_error = redact_secrets(str(exc))
    talk = {
        "base_url": base_url,
        "path": str(talk_config.config_path()),
        "token_file": token_file.status_payload(),
    }
    if base_url_error is not None:
        talk["base_url_error"] = base_url_error
    if args.json:
        _print_json({"talk": talk, **data})
        return 0
    print("## Толк")
    if base_url_error is not None:
        print(f"- base_url = (ошибка чтения config.toml: {base_url_error})")
    else:
        print(f"- base_url = {talk['base_url'] or '(не задан)'}")
    print(f"- config.toml = {talk['path']}")
    token = talk["token_file"]
    print(
        f"- token_file: present={token['present']} usable={token['usable']} "
        f"mode={token['mode'] or '—'} ({token['path']})"
    )
    print()
    print("# Конфигурация проекта-хозяина (.ktalk.toml)\n")
    if host_config is None:
        print("(конфиг не найден — машинные дефолты)")
        return 0
    for section_name in ("registry", "directories", "routing", "integrations"):
        section = data[section_name]
        print(f"## {section_name}")
        if not section:
            print("(не объявлено)")
        else:
            for key, value in section.items():
                print(f"- {key} = {value}")
    return 0
