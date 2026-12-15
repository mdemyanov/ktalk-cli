"""Находка 2 (Minor) security review ADR-027 (SEC-001, 2026-09-21) —
`talk_config.write_base_url` и `token_file.write_token` создают родительский
каталог, не проверяя, что путь (или его уже существующий родитель) не симлинк —
другой локальный пользователь может подложить симлинк на чужой каталог.
Ожидаемое поведение: отказ, ничего не записано, за симлинком не идём молча.
"""

from __future__ import annotations

import os
from pathlib import Path


def test_write_base_url_refuses_symlinked_parent_directory(tmp_path):
    """Родительский каталог config.toml — симлинк на чужой каталог: отказ,
    запись не производится, за симлинком не идём."""
    import pytest

    real_target = tmp_path / "attacker-controlled"
    real_target.mkdir()
    xdg = Path(os.environ["XDG_CONFIG_HOME"])
    xdg.mkdir(parents=True, exist_ok=True)
    (xdg / "ktalk-mcp").symlink_to(real_target, target_is_directory=True)

    from ktalk_cli.talk_config import write_base_url

    with pytest.raises((ValueError, OSError)):
        write_base_url("https://x.ktalk.ru")

    assert list(real_target.iterdir()) == []


def test_write_token_refuses_symlinked_parent_directory(tmp_path):
    """Тот же класс атаки на файл токена (`token_file.write_token`)."""
    import pytest

    real_target = tmp_path / "attacker-controlled-token"
    real_target.mkdir()
    xdg = Path(os.environ["XDG_CONFIG_HOME"])
    xdg.mkdir(parents=True, exist_ok=True)
    (xdg / "ktalk-mcp").symlink_to(real_target, target_is_directory=True)

    from ktalk_cli.token_file import write_token

    with pytest.raises((ValueError, OSError)):
        write_token("talkusr." + "A" * 20)

    assert list(real_target.iterdir()) == []


def test_write_token_normal_path_still_works_without_symlink():
    """Регрессия: обычная (без симлинка) запись токена продолжает работать после
    добавления guard'а."""
    from ktalk_cli.token_file import read_token, write_token

    write_token("talkusr." + "B" * 20)

    assert read_token() == "talkusr." + "B" * 20


def test_write_base_url_normal_path_still_works_without_symlink():
    """Регрессия: обычная запись base_url продолжает работать после guard'а."""
    from ktalk_cli.talk_config import read_base_url, write_base_url

    write_base_url("https://normal.ktalk.ru")

    assert read_base_url() == "https://normal.ktalk.ru"
