"""Находка 1 (Major) security review ADR-027 (SEC-001, 2026-09-21) —
`talk_config.write_base_url` экранирует только `\\` и `"`, но не control-символы
(`\n`, `\r`, `\t`, любой `< 0x20`). Значение с ними проходит валидацию URL и
портит TOML-документ на диске (следующее чтение падает `KTalkConfigError`).
Ожидаемое поведение после фикса: `ValueError` ДО записи, файла нет (тот же
путь отказа, что у неверной схемы URL).
"""

from __future__ import annotations

import pytest


@pytest.mark.parametrize("bad_char", ["\n", "\r", "\t", "\x00", "\x1b"])
def test_write_base_url_rejects_control_characters_before_write(bad_char):
    """Значение с control-символом отклоняется ДО записи — файла не появляется."""
    from ktalk_cli.talk_config import config_path, write_base_url

    candidate = f'https://x.ktalk.ru{bad_char}injected = "pwn"'

    with pytest.raises(ValueError) as exc_info:
        write_base_url(candidate)

    assert candidate not in str(exc_info.value)
    assert not config_path().exists()


def test_write_base_url_control_character_probe_from_task_does_not_corrupt_file():
    """Зонд из задачи: перенос строки внутри значения не пишет постороннюю
    TOML-строку и не портит файл для последующего чтения."""
    from ktalk_cli.talk_config import config_path, write_base_url

    with pytest.raises(ValueError):
        write_base_url('https://x\ninjected = "pwn"')

    assert not config_path().exists()
