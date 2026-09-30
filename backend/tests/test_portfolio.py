from datetime import datetime, timezone

from app.db.models import PortfolioSnapshot
from app.services.portfolio import _delta


def snapshot(total_value: float | None) -> PortfolioSnapshot:
    return PortfolioSnapshot(
        cash_balance=total_value,
        positions_value=0.0,
        total_value=total_value,
        created_at=datetime.now(timezone.utc),
    )


def test_delta_unavailable_without_baseline():
    result = _delta(snapshot(100.0), None)
    assert result == {"absolute": None, "pct": None, "available": False}


def test_delta_unavailable_when_latest_total_is_none():
    result = _delta(snapshot(None), snapshot(100.0))
    assert result["available"] is False


def test_delta_unavailable_when_baseline_total_is_none():
    result = _delta(snapshot(100.0), snapshot(None))
    assert result["available"] is False


def test_delta_computes_absolute_and_pct_gain():
    result = _delta(snapshot(110.0), snapshot(100.0))
    assert result["available"] is True
    assert result["absolute"] == 10.0
    assert result["pct"] == 0.1


def test_delta_computes_absolute_and_pct_loss():
    result = _delta(snapshot(90.0), snapshot(100.0))
    assert result["absolute"] == -10.0
    assert result["pct"] == -0.1


def test_delta_pct_none_when_baseline_total_is_zero():
    result = _delta(snapshot(10.0), snapshot(0.0))
    assert result["available"] is True
    assert result["absolute"] == 10.0
    assert result["pct"] is None
