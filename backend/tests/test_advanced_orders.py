import asyncio
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app import safety
from app.api.positions import adjust_risk
from app.db.models import Position
from app.monitor import loop
from app.schemas.position import OpenPositionRequest, RiskAdjustRequest
from app.services import pending_orders
from app.services.advanced_order_rules import advance_trail, trailing_bid, validate_duration
from app.services.order_reconciliation import normalized_order
from tests.test_trading_features import database_case, pending, remote


def test_trail_activates_at_first_bid_ratchets_and_triggers_below_peak():
    row = SimpleNamespace(trailing_stop=0.1, trailing_high_water=None)
    assert not advance_trail(row, 0.4)
    assert row.trailing_high_water == 0.4
    assert not advance_trail(row, 0.6)
    assert not advance_trail(row, 0.55)
    assert row.trailing_high_water == 0.6
    assert advance_trail(row, 0.53)
    assert row.trailing_high_water == 0.6
    assert not advance_trail(row, None)


@pytest.mark.parametrize(
    "book",
    [
        {"asset_id": "other", "bids": [{"price": ".5", "size": "5"}]},
        {"timestamp": str(int((time.time() - 60) * 1000)), "bids": [{"price": ".5", "size": "5"}]},
        {"timestamp": "NaN", "bids": [{"price": ".5", "size": "5"}]},
        {"bids": [{"price": "NaN", "size": "5"}]},
        {"bids": [{"price": ".5", "size": "0"}]},
        {"bids": []},
    ],
)
def test_trailing_quote_rejects_stale_wrong_token_and_invalid_books(book):
    assert asyncio.run(trailing_bid(SimpleNamespace(orderbook=AsyncMock(return_value=book)), "token")) is None


def test_trailing_quote_uses_best_bid_for_the_owned_token():
    client = SimpleNamespace(
        orderbook=AsyncMock(
            return_value={
                "asset_id": "token",
                "timestamp": str(int(time.time() * 1000)),
                "bids": [{"price": ".4", "size": "5"}, {"price": ".45", "size": "2"}],
                "asks": [{"price": ".6", "size": "10"}],
            }
        )
    )
    assert asyncio.run(trailing_bid(client, "token")) == 0.45
    client.orderbook.assert_awaited_once_with("token")


@pytest.mark.parametrize(
    "duration,expiry", [("FAK", None), ("GTD", None), ("GTD", 1), ("GTD", True), ("GTC", int(time.time() + 500))]
)
def test_invalid_duration_is_rejected(duration, expiry):
    with pytest.raises(HTTPException):
        validate_duration(duration, expiry)


def test_schema_rejects_market_expiry_and_accepts_expiring_limit():
    terms = dict(
        request_id="test-schema-request",
        token_id="token",
        condition_id="condition",
        question="Question",
        outcome="Yes",
        shares=5,
    )
    with pytest.raises(ValueError):
        OpenPositionRequest(**terms, order_type="market", time_in_force="GTD", expiration=int(time.time() + 500))
    row = OpenPositionRequest(
        **terms,
        order_type="limit",
        limit_price=0.5,
        time_in_force="GTD",
        expiration=int(time.time() + 500),
        trailing_stop=0.05,
    )
    assert row.trailing_stop == 0.05


def test_invalid_replacement_expiry_never_cancels_original(monkeypatch):
    monkeypatch.setattr(safety, "get_settings", lambda: SimpleNamespace(live_trading="1"))

    async def case(session, factory):
        order = pending()
        session.add(order)
        await session.commit()
        client = SimpleNamespace(cancel_order=AsyncMock(), place_limit_order=AsyncMock())
        with pytest.raises(HTTPException):
            await pending_orders.edit_pending_order(client, session, order, time_in_force="GTD", expiration=1)
        client.cancel_order.assert_not_awaited()
        client.place_limit_order.assert_not_awaited()
        assert order.status == "OPEN"

    database_case(case)


def test_replace_preserves_expiry_and_uses_remaining_after_cancellation(monkeypatch):
    monkeypatch.setattr(safety, "get_settings", lambda: SimpleNamespace(live_trading="1"))

    async def cancel(client, session, order):
        order.filled_size = 3
        order.status = "CANCELLED"
        await session.commit()

    monkeypatch.setattr(pending_orders, "cancel_pending_order", cancel)

    async def case(session, factory):
        expiry = int(time.time() + 600)
        order = pending(size=10, filled_size=2, time_in_force="GTD", expiration=expiry, trailing_stop=0.05)
        session.add(order)
        await session.commit()
        client = SimpleNamespace(
            clob_info=AsyncMock(return_value={"tick_size": ".01"}),
            place_limit_order=AsyncMock(return_value={"clob_order_id": "replacement"}),
        )
        result = await pending_orders.edit_pending_order(client, session, order, price=0.45)
        assert result.size == 7 and result.expiration == expiry and result.trailing_stop == 0.05
        assert client.place_limit_order.call_args.kwargs["expiration"] == expiry
        assert client.place_limit_order.call_args.kwargs["order_type"] == "GTD"

    database_case(case)


def test_local_trailing_edit_needs_no_exchange_and_can_be_disabled():
    async def case(session, factory):
        order = pending(purpose="open", trailing_stop=0.05)
        session.add(order)
        await session.commit()
        result = await pending_orders.edit_pending_order(
            SimpleNamespace(), session, order, update_trailing=True, trailing_stop=None
        )
        assert result.id == order.id and result.trailing_stop is None

    database_case(case)


def test_peak_survives_session_restart_and_unchanged_risk_save():
    async def case(session, factory):
        position = Position(
            token_id="token",
            team="Team",
            question="Question",
            entry_price=0.5,
            shares=5,
            status="OPEN",
            trailing_stop=0.1,
            trailing_high_water=0.8,
        )
        session.add(position)
        await session.commit()
        async with factory() as restarted:
            restored = await restarted.get(Position, position.id)
            assert restored.trailing_high_water == 0.8
            await adjust_risk(restored.id, RiskAdjustRequest(stop_loss=0.3, trailing_stop=0.1), restarted)
            assert restored.trailing_high_water == 0.8
            await adjust_risk(restored.id, RiskAdjustRequest(trailing_stop=None), restarted)
            assert restored.trailing_high_water is None and restored.trailing_stop is None

    database_case(case)


@pytest.mark.parametrize("live", ["0", "1"])
def test_trailing_exit_uses_live_gate_and_reuses_existing_cancel_before_sell(monkeypatch, live):
    monkeypatch.setattr(safety, "get_settings", lambda: SimpleNamespace(live_trading=live))
    monkeypatch.setattr(loop, "_fetch_price_and_metadata", AsyncMock(return_value=(0.5, {})))
    monkeypatch.setattr(loop, "fetch_price_and_metadata", AsyncMock(return_value=(0.5, {})))
    monkeypatch.setattr(loop, "trailing_bid", AsyncMock(return_value=0.71))
    monkeypatch.setattr(loop, "account_summary", AsyncMock(return_value={"balance": 100}))

    async def passthrough(session, client, request_id, operation, payload, callback):
        return await callback(client)

    monkeypatch.setattr(loop, "execute_submission", passthrough)

    async def case(session, factory):
        position = Position(
            token_id="token-1",
            team="Team",
            question="Question",
            entry_price=0.5,
            shares=5,
            status="OPEN",
            stop_loss=0.95,
            take_profit=2,
            trailing_stop=0.1,
            trailing_high_water=0.8,
        )
        session.add(position)
        await session.commit()
        session.add(pending(side="sell", purpose="exit", position_id=position.id))
        await session.commit()
        events = []

        async def cancel(*args):
            events.append("cancel")
            return {"canceled": ["order-1"]}

        async def sell(*args, **kwargs):
            events.append("sell")
            return {}

        client = SimpleNamespace(
            list_open_orders=AsyncMock(return_value=[]),
            get_order=AsyncMock(return_value=remote()),
            cancel_order=AsyncMock(side_effect=cancel),
            place_market_order=AsyncMock(side_effect=sell),
        )
        broadcaster = SimpleNamespace(broadcast=AsyncMock())
        await loop.run_monitor_cycle(client, session, broadcaster)
        assert events == (["cancel", "sell"] if live == "1" else [])
        assert position.status == ("CLOSED_TRAILING" if live == "1" else "OPEN")
        assert position.trailing_high_water == 0.8

    database_case(case)


def test_imported_expiring_order_keeps_its_duration():
    expiry = int(time.time() + 500)
    result = normalized_order(remote(order_type="GTD", expiration=str(expiry)))
    assert result["time_in_force"] == "GTD" and result["expiration"] == expiry


def test_expiring_limit_wire_terms_and_completed_replay_after_expiry(monkeypatch):
    import json

    import app.services.advanced_order_rules as rules
    from app.api.positions import open_position
    from tests.test_submission_intents import accepted, client_for

    monkeypatch.setattr(safety, "get_settings", lambda: SimpleNamespace(live_trading="1"))

    async def case(session, factory):
        writes = []

        def handler(request):
            if request.method == "POST":
                writes.append(json.loads(request.content))
            return accepted(request)

        client = await client_for(handler)
        try:
            expiry = int(time.time() + 120)
            body = OpenPositionRequest(
                request_id="expiring-limit-replay",
                token_id="token",
                condition_id="condition",
                question="Question",
                outcome="Yes",
                shares=5,
                order_type="limit",
                limit_price=0.5,
                time_in_force="GTD",
                expiration=expiry,
                trailing_stop=0.05,
                confirm=True,
            )
            result = await open_position(body, session, client)
            assert result["submission_status"] == "COMPLETED"
            assert writes[0]["order_type"] == "GTD" and writes[0]["expiration"] == expiry
            monkeypatch.setattr(rules.time, "time", lambda: expiry + 100)
            replay = OpenPositionRequest(**body.model_dump())
            assert (await open_position(replay, session, client))["id"] == result["id"]
            assert len(writes) == 1
        finally:
            await client.aclose()

    database_case(case)
