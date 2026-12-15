"""Shared test fixtures for ktalk-mcp."""

from __future__ import annotations

import os
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _isolated_xdg_dirs(tmp_path, monkeypatch):
    """QA-007 (ADR-016): санкция записи живёт в `$XDG_CONFIG_HOME/ktalk`, подтверждения
    и журнал — в `$XDG_STATE_HOME/ktalk`. Без этой изоляции прогон писал бы их в
    настоящий `$HOME` пользователя и выдавал бы санкцию машине из-под тестов.
    Тест, которому нужен свой путь, перекрывает переменную своим `monkeypatch`.
    """
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg-state"))


@pytest.fixture
def file_config(monkeypatch):
    """ADR-027: рабочая конфигурация нового контура — файл токена + `config.toml`
    в изолированном `XDG_CONFIG_HOME` (autouse-фикстура выше), без единой
    `KTALK_*` в окружении.

    Замена снятого ADR-027 сетапа `KTALK_SESSION_TOKEN`/`KTALK_BASE_URL`
    переменными окружения: после 4.0.0 переменные не читаются ни на одном шаге,
    и тест, написанный на них, стал бы ложно-красным/ложно-зелёным. Предмет
    таких тестов — поведение команды на рабочей конфигурации, не чтение env.
    Тест, которому нужен другой токен/адрес или их отсутствие, пишет файлы
    сам, без этой фикстуры.

    Пять снятых переменных вычищаются из окружения явно: иначе наследованная
    от машины разработчика `KTALK_*` (например, экспорт из `~/.zshrc`) делала бы
    тест зависимым от окружения запуска — обнаружение снятых переменных (FR-D)
    её честно называет, и ассерты на пустой `legacy_env` ломались бы.
    """
    for name in (
        "KTALK_SESSION_TOKEN",
        "KTALK_PERSONAL_API_KEY",
        "KTALK_REGISTRY_DB",
        "KTALK_BASE_URL",
        "KTALK_TOKEN_FILE",
    ):
        monkeypatch.delenv(name, raising=False)
    from ktalk_cli.token_file import write_token

    # ADR-029 (FR-1): значение файла — PAT-формы (`talkusr.` + 16-60 букв/цифр,
    # синтетическая фикстура, не боевой ключ); session-форма отставная и
    # валидатором записи больше не принимается.
    write_token("talkusr.FILEtoken00000000001a")
    root = Path(os.environ["XDG_CONFIG_HOME"]) / "ktalk-mcp"
    root.mkdir(parents=True, exist_ok=True)
    (root / "config.toml").write_text(
        'schema_version = 1\n\n[talk]\nbase_url = "https://test.ktalk.ru"\n',
        encoding="utf-8",
    )
