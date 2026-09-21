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


