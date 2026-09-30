from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import safety


def _patch_live_trading(monkeypatch, value: str):
    monkeypatch.setattr(safety, "get_settings", lambda: SimpleNamespace(live_trading=value))


def test_blocked_when_live_trading_disabled_even_if_confirmed(monkeypatch):
    _patch_live_trading(monkeypatch, "0")
    with pytest.raises(HTTPException) as excinfo:
        safety.assert_live_confirmed(confirm=True)
    assert excinfo.value.status_code == 403


def test_blocked_when_not_confirmed_even_if_live_trading_enabled(monkeypatch):
    _patch_live_trading(monkeypatch, "1")
    with pytest.raises(HTTPException) as excinfo:
        safety.assert_live_confirmed(confirm=False)
    assert excinfo.value.status_code == 400


def test_passes_when_live_trading_enabled_and_confirmed(monkeypatch):
    _patch_live_trading(monkeypatch, "1")
    safety.assert_live_confirmed(confirm=True)  # should not raise


def test_blocked_when_neither_condition_met(monkeypatch):
    _patch_live_trading(monkeypatch, "0")
    with pytest.raises(HTTPException) as excinfo:
        safety.assert_live_confirmed(confirm=False)
    # environment gate is checked first
    assert excinfo.value.status_code == 403
