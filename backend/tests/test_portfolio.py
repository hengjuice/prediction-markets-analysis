import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.models import PortfolioSnapshot
from app.services.portfolio import _delta, portfolio_summary


def snapshot(total_value: float | None) -> PortfolioSnapshot:
    return PortfolioSnapshot(
        cash_balance=total_value,
        positions_value=0.0,
        total_value=total_value,
        created_at=datetime.now(UTC),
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


def summary_for(rows: list[tuple[datetime, float | None]]) -> dict:
    async def run():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(PortfolioSnapshot.__table__.create)
            async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                for created_at, value in rows:
                    session.add(
                        PortfolioSnapshot(
                            cash_balance=value,
                            positions_value=0,
                            total_value=value,
                            created_at=created_at,
                        )
                    )
                await session.commit()
                return await portfolio_summary(session)
        finally:
            await engine.dispose()

    return asyncio.run(run())


def test_short_history_shows_partial_change_for_every_window():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    result = summary_for([(start, 100), (start + timedelta(minutes=40), 110)])
    for window in ("1h", "24h", "7d", "30d"):
        delta = result["lookbacks"][window]
        assert delta["available"] is True
        assert delta["partial"] is True
        assert delta["absolute"] == 10
        assert delta["pct"] == 0.1
        assert delta["baseline_as_of"] is not None


def test_complete_windows_use_their_own_baselines_even_when_latest_is_old():
    end = datetime(2026, 2, 1, tzinfo=UTC)
    result = summary_for(
        [
            (end - timedelta(days=31), 50),
            (end - timedelta(days=30), 60),
            (end - timedelta(days=7), 70),
            (end - timedelta(hours=24), 80),
            (end - timedelta(hours=1), 90),
            (end, 100),
        ]
    )
    for window, expected in (("1h", 10), ("24h", 20), ("7d", 30), ("30d", 40)):
        delta = result["lookbacks"][window]
        assert delta["partial"] is False
        assert delta["absolute"] == expected


def test_first_snapshot_shows_zero_change():
    result = summary_for([(datetime(2026, 1, 1, tzinfo=UTC), 100)])
    assert result["lookbacks"]["1h"]["absolute"] == 0
    assert result["lookbacks"]["1h"]["partial"] is True
    assert result["lookbacks"]["all"]["absolute"] == 0


def test_missing_valuations_remain_unavailable():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    for rows in ([], [(start, None)], [(start, 100), (start + timedelta(hours=1), None)]):
        result = summary_for(rows)
        assert all(not delta["available"] for delta in result["lookbacks"].values())


def test_partial_history_starts_at_first_valid_valuation():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    result = summary_for(
        [
            (start, None),
            (start + timedelta(minutes=10), 0),
            (start + timedelta(minutes=40), 10),
        ]
    )
    delta = result["lookbacks"]["1h"]
    assert delta["available"] is True
    assert delta["absolute"] == 10
    assert delta["pct"] is None
    assert delta["partial"] is True
