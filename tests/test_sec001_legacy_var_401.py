"""Находка 3 (Minor) security review ADR-027 (SEC-001, 2026-09-21) — issue #13:
`auth.classify_response` при 401 упоминает `KTALK_SESSION_TOKEN` безусловно —
переменная снята ADR-027 как источник значения. Текст должен идти через тот же
`_with_legacy_notice`, что и остальные отказы конфигурации: переменная
называется только когда она реально задана.
"""

from __future__ import annotations

import pytest


def test_classify_response_401_does_not_mention_legacy_session_var_when_unset(monkeypatch):
    """KTALK_SESSION_TOKEN не задана: текст 401 её не упоминает вовсе."""
    monkeypatch.delenv("KTALK_SESSION_TOKEN", raising=False)

    from ktalk_cli.auth import KTalkAuthError, classify_response

    class _Resp:
        status_code = 401

    with pytest.raises(KTalkAuthError) as exc_info:
        classify_response(_Resp())

    assert "KTALK_SESSION_TOKEN" not in str(exc_info.value)


def test_classify_response_401_names_legacy_var_when_it_is_actually_set(monkeypatch):
    """KTALK_SESSION_TOKEN задана (частая причина — блок `env` в settings.json):
    текст 401 называет это по имени, не молчит — но не через жёстко зашитую,
    безусловную фразу."""
    monkeypatch.setenv("KTALK_SESSION_TOKEN", "some-value-that-must-not-leak")

    from ktalk_cli.auth import KTalkAuthError, classify_response

    class _Resp:
        status_code = 401

    with pytest.raises(KTalkAuthError) as exc_info:
        classify_response(_Resp())

    message = str(exc_info.value)
    assert "KTALK_SESSION_TOKEN" in message
    assert "some-value-that-must-not-leak" not in message
