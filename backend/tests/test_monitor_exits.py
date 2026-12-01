"""Monitor-cycle exit behaviour: bid-based triggers, escalation from
fill-or-kill to fill-and-kill after repeated rejections, and concurrent
position pricing."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
from sqlalchemy import select

from app import safety
from app.db.models import OrderSubmission, Position
from app.monitor import loop
from tests.test_submission_intents import accepted, client_for
from tests.test_trading_features import database_case


def _position(**overrides):
    values = {
        "token_id": "token",
        "team": "Team",
        "question": "Question",
        "entry_price": 0.5,
        "shares": 5,
        "status": "OPEN",
        "stop_loss": 0.2,
        "take_profit": 0.5,
        "stop_loss_enabled": True,
        "take_profit_enabled": True,
    }
    values.update(overrides)
    return Position(**values)


def _passthrough_submissions(monkeypatch):
    async def passthrough(session, client, request_id, operation, payload, callback):
        return await callback(client)

    monkeypatch.setattr(loop, "execute_submission", passthrough)


def _live(monkeypatch, listing_price, bid):
    monkeypatch.setattr(safety, "get_settings", lambda: SimpleNamespace(live_trading="1"))
    monkeypatch.setattr(loop, "_fetch_price_and_metadata", AsyncMock(return_value=(listing_price, {})))
    monkeypatch.setattr(loop, "trailing_bid", AsyncMock(return_value=bid))
    monkeypatch.setattr(loop, "account_summary", AsyncMock(return_value={"balance": 100}))


def test_stop_loss_triggers_on_best_bid_when_listing_price_is_above_the_stop(monkeypatch):
    # Listing 0.45 is -10% (no stop at -20%); the bid a sale would get is 0.38 (-24%).
    _live(monkeypatch, listing_price=0.45, bid=0.38)
    _passthrough_submissions(monkeypatch)

    async def case(session, factory):
        row = _position()
        session.add(row)
        await session.commit()
        client = SimpleNamespace(
            list_open_orders=AsyncMock(return_value=[]), place_market_order=AsyncMock(return_value={})
        )
        await loop.run_monitor_cycle(client, session, SimpleNamespace(broadcast=AsyncMock()))
        assert row.status == "CLOSED_STOP"
        assert row.exit_price == 0.38
        client.place_market_order.assert_awaited_once_with("token", "sell", 5, order_type="FOK")

    database_case(case)


def test_take_profit_waits_for_the_bid_and_snapshot_shows_bid_basis(monkeypatch):
    # Listing 0.8 would be +60% (target +50%), but a sale would only get 0.7.
    _live(monkeypatch, listing_price=0.8, bid=0.7)
    _passthrough_submissions(monkeypatch)

    async def case(session, factory):
        session.add(_position())
        await session.commit()
        client = SimpleNamespace(
            list_open_orders=AsyncMock(return_value=[]), place_market_order=AsyncMock(return_value={})
        )
        broadcaster = SimpleNamespace(broadcast=AsyncMock())
        await loop.run_monitor_cycle(client, session, broadcaster)
        client.place_market_order.assert_not_awaited()
        snapshot = broadcaster.broadcast.call_args.args[0]["positions"][0]
        assert snapshot["status"] == "Open"
        assert snapshot["current_price"] == 0.7 and snapshot["price_basis"] == "best_bid"

    database_case(case)


def test_unavailable_bid_falls_back_to_listing_price(monkeypatch):
    _live(monkeypatch, listing_price=0.3, bid=None)
    _passthrough_submissions(monkeypatch)

    async def case(session, factory):
        row = _position()
        session.add(row)
        await session.commit()
        client = SimpleNamespace(
            list_open_orders=AsyncMock(return_value=[]), place_market_order=AsyncMock(return_value={})
        )
        await loop.run_monitor_cycle(client, session, SimpleNamespace(broadcast=AsyncMock()))
        assert row.status == "CLOSED_STOP"

    database_case(case)


def test_unprotected_position_does_not_fetch_a_bid(monkeypatch):
    _live(monkeypatch, listing_price=0.3, bid=0.3)

    async def case(session, factory):
        session.add(_position(stop_loss_enabled=False, take_profit_enabled=False))
        await session.commit()
        client = SimpleNamespace(list_open_orders=AsyncMock(return_value=[]))
        await loop.run_monitor_cycle(client, session, SimpleNamespace(broadcast=AsyncMock()))
        loop.trailing_bid.assert_not_awaited()

    database_case(case)


def test_repeated_fok_rejections_escalate_to_partial_fak_exit(monkeypatch):
    monkeypatch.setattr(safety, "get_settings", lambda: SimpleNamespace(live_trading="1"))
    monkeypatch.setattr(loop, "_fetch_price_and_metadata", AsyncMock(return_value=(0.2, {})))
    monkeypatch.setattr(loop, "trailing_bid", AsyncMock(return_value=None))
    monkeypatch.setattr(loop, "account_summary", AsyncMock(return_value={"balance": 100}))
    monkeypatch.setattr("app.services.managed_positions.asyncio.sleep", AsyncMock())

    async def case(session, factory):
        row = _position()
        session.add(row)
        await session.commit()
        orders = []
        balances = [5, 2, 2, 0]

        def handler(request):
            if request.url.path == "/v1/orders/market":
                body = json.loads(request.content)
                orders.append((body["order_type"], float(body["amount"])))
                if body["order_type"] == "FOK":
                    return httpx.Response(422, json={"error": "Not enough liquidity"})
            if request.url.path == "/v1/orders" and request.method == "GET":
                return httpx.Response(200, json=[])
            if request.url.path == "/v1/balance":
                # The last balance repeats: a zero balance is re-polled.
                return httpx.Response(200, json={"balance": balances.pop(0) if len(balances) > 1 else balances[0]})
            return accepted(request)

        client = await client_for(handler)
        broadcaster = SimpleNamespace(broadcast=AsyncMock())

        def status():
            return broadcaster.broadcast.call_args.args[0]["positions"][0]["status"]

        try:
            for attempt in range(1, loop.FAK_AFTER_REJECTIONS + 1):
                await loop.run_monitor_cycle(client, session, broadcaster)
                assert row.status == "OPEN"
                assert status().startswith(f"Exit rejected ({attempt}x)")
            assert "sells available liquidity" in status()
            assert orders == [("FOK", 5.0)] * loop.FAK_AFTER_REJECTIONS

            # Book absorbs 3 of 5 shares: the position keeps the remainder
            # and gets a fresh identity for the next attempt.
            await loop.run_monitor_cycle(client, session, broadcaster)
            assert orders[-1] == ("FAK", 5.0)
            assert row.status == "OPEN" and row.shares == 2 and row.exit_request_id is None
            assert status() == "Partially exited; selling remainder"

            await loop.run_monitor_cycle(client, session, broadcaster)
            assert orders[-1] == ("FAK", 2.0)
            assert row.status == "CLOSED_STOP"
            statuses = (await session.scalars(select(OrderSubmission.status))).all()
            assert sorted(statuses) == ["COMPLETED"] * 2 + ["REJECTED"] * loop.FAK_AFTER_REJECTIONS
        finally:
            await client.aclose()

    database_case(case)


def test_positions_are_priced_concurrently(monkeypatch):
    monkeypatch.setattr(safety, "get_settings", lambda: SimpleNamespace(live_trading="0"))
    monkeypatch.setattr(loop, "trailing_bid", AsyncMock(return_value=None))
    monkeypatch.setattr(loop, "account_summary", AsyncMock(return_value={"balance": 100}))
    active = 0
    peak = 0

    async def slow_price(client, row):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        return 0.5, {}

    monkeypatch.setattr(loop, "_fetch_price_and_metadata", slow_price)

    async def case(session, factory):
        for index in range(4):
            session.add(_position(token_id=f"token-{index}"))
        await session.commit()
        client = SimpleNamespace(list_open_orders=AsyncMock(return_value=[]))
        broadcaster = SimpleNamespace(broadcast=AsyncMock())
        await loop.run_monitor_cycle(client, session, broadcaster)
        assert peak == 4
        assert len(broadcaster.broadcast.call_args.args[0]["positions"]) == 4

    database_case(case)
