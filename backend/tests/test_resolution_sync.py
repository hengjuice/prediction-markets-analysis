import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from app.db.models import ExecutionMarketMetadata, Position
from app.monitor.resolution_sync import ResolutionSync, refresh_resolutions, settlement_price
from tests.test_trading_features import database_case


@pytest.mark.parametrize(
    "detail,token,expected",
    [
        (
            {"closed": True, "tokens": [{"token_id": "yes", "winner": True}, {"token_id": "no", "winner": False}]},
            "yes",
            1,
        ),
        (
            {"closed": True, "tokens": [{"token_id": "yes", "winner": True}, {"token_id": "no", "winner": False}]},
            "no",
            0,
        ),
        ({"closed": False, "tokens": [{"token_id": "yes", "winner": True}]}, "yes", None),
        ({"closed": True, "tokens": [{"token_id": "yes", "winner": False}]}, "yes", None),
        ({"closed": True, "tokens": [{"token_id": "different", "winner": True}]}, "yes", None),
        ({"closed": True, "tokens": [{"token_id": "yes", "winner": "true"}]}, "yes", None),
        ({"closed": True}, "yes", None),
        ({"closed": "true", "tokens": [{"token_id": "yes", "winner": True}]}, "yes", None),
    ],
)
def test_resolution_needs_verified_winner_and_matching_token(detail, token, expected):
    assert settlement_price(detail, token) == expected


def row(token, condition="condition"):
    return Position(
        token_id=token, condition_id=condition, team="Test", question="Test", entry_price=0.4, shares=5, status="OPEN"
    )


def test_resolution_closes_both_outcomes_once_and_updates_history_cache_without_trading():
    async def case(session, factory):
        session.add_all([row("yes"), row("no")])
        await session.commit()
        client = SimpleNamespace(
            email="test@example.com",
            _ledger_base_url="http://test",
            market_detail=AsyncMock(
                return_value={
                    "closed": True,
                    "tokens": [{"token_id": "yes", "winner": True}, {"token_id": "no", "winner": False}],
                }
            ),
            place_market_order=AsyncMock(),
            cancel_order=AsyncMock(),
            balance=AsyncMock(),
        )
        event = await refresh_resolutions(client, factory)
        assert len(event["position_ids"]) == 2
        client.market_detail.assert_awaited_once_with("condition")
        async with factory() as read:
            positions = (await read.scalars(select(Position).order_by(Position.token_id))).all()
            assert all(p.status == "CLOSED_RESOLVED" and p.exit_price_source == "resolution" for p in positions)
            assert [p.exit_price for p in positions] == [0, 1]
            assert len((await read.scalars(select(ExecutionMarketMetadata))).all()) == 1
            closed_at = positions[0].closed_at
        assert (await refresh_resolutions(client, factory))["position_ids"] == []
        async with factory() as read:
            assert (await read.get(Position, positions[0].id)).closed_at == closed_at
        client.place_market_order.assert_not_called()
        client.cancel_order.assert_not_called()
        client.balance.assert_not_called()

    database_case(case)


def test_one_failed_resolution_does_not_hide_another_market():
    async def case(session, factory):
        session.add_all([row("yes", "good"), row("other", "bad"), row("legacy", None)])
        await session.commit()

        async def detail(condition):
            if condition == "bad":
                raise TimeoutError()
            return {"closed": True, "tokens": [{"token_id": "yes", "winner": True}]}

        client = SimpleNamespace(email="test@example.com", market_detail=AsyncMock(side_effect=detail))
        event = await refresh_resolutions(client, factory)
        assert len(event["position_ids"]) == 1
        async with factory() as read:
            states = {p.token_id: p.status for p in (await read.scalars(select(Position))).all()}
            assert states == {"yes": "CLOSED_RESOLVED", "other": "OPEN", "legacy": "OPEN"}

    database_case(case)


def test_resolution_worker_pushes_event_and_wakes_monitor(monkeypatch):
    async def run():
        import app.monitor.resolution_sync as module

        event = {"type": "positions_resolved", "position_ids": [1], "closed_at": "2026-11-18T00:00:00+00:00"}
        monkeypatch.setattr(module, "refresh_resolutions", AsyncMock(return_value=event))
        ready = asyncio.Event()

        async def broadcast(message):
            assert message == event
            ready.set()

        wake = asyncio.Event()
        worker = ResolutionSync(None, None, SimpleNamespace(broadcast=broadcast), wake)
        await worker.start()
        try:
            await asyncio.wait_for(ready.wait(), 1)
            assert wake.is_set()
        finally:
            await worker.stop()

    asyncio.run(run())
