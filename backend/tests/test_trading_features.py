import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import safety
from app.clients.trading_desk_client import TradingDeskClient, TradingDeskError
from app.db.base import Base
from app.db.models import PendingOrder, Position
from app.monitor import loop, manager
from app.services.order_reconciliation import reconcile_open_orders, track_order
from app.services.order_rules import get_order_rules, validate_limit_order
from app.services.pending_orders import check_pending_orders, edit_pending_order


def database_case(callback):
    async def run():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                await callback(session, async_sessionmaker(engine, expire_on_commit=False))
        finally:
            await engine.dispose()

    asyncio.run(run())


def pending(**overrides):
    return PendingOrder(
        **{
            "clob_order_id": "order-1",
            "token_id": "token-1",
            "condition_id": "condition-1",
            "side": "buy",
            "price": 0.4,
            "size": 5,
            "status": "OPEN",
            "purpose": "unmanaged",
            "question": "Will it win?",
            "outcome": "Yes",
            "strategy": "unmanaged",
            **overrides,
        }
    )


def remote(**overrides):
    return {
        "id": "order-1",
        "asset_id": "token-1",
        "market": "condition-1",
        "side": "BUY",
        "price": "0.4",
        "original_size": "5",
        "status": "LIVE",
        "size_matched": "0",
        **overrides,
    }


@pytest.mark.parametrize("envelope", ["list", "data", "orders"])
def test_discovery_is_idempotent_and_does_not_enable_management(envelope):
    async def case(session, factory):
        rows = [remote(), remote(), remote(id="bad", price="NaN")]
        response = rows if envelope == "list" else {envelope: rows}
        client = SimpleNamespace(list_open_orders=AsyncMock(return_value=response))
        assert await reconcile_open_orders(client, session) == 1
        assert await reconcile_open_orders(client, session) == 0
        order = (await session.scalars(select(PendingOrder))).one()
        assert order.purpose == "unmanaged"
        assert order.stop_loss is None and order.take_profit is None
        assert (await session.scalars(select(Position))).all() == []

    database_case(case)


def test_missing_remote_order_does_not_imply_cancelled_or_filled():
    async def case(session, factory):
        order = pending(purpose="open", strategy="managed_manual")
        session.add(order)
        await session.commit()
        client = SimpleNamespace(list_open_orders=AsyncMock(return_value=[]))
        await reconcile_open_orders(client, session)
        assert order.status == "OPEN" and order.purpose == "open"
        client.list_open_orders.return_value = None
        with pytest.raises(ValueError):
            await reconcile_open_orders(client, session)
        assert order.status == "OPEN"

    database_case(case)


def test_unmanaged_fill_never_creates_automatic_position():
    async def case(session, factory):
        order = pending()
        session.add(order)
        await session.commit()
        client = SimpleNamespace(get_order=AsyncMock(return_value=remote(status="MATCHED", size_matched="5")))
        await check_pending_orders(client, session)
        assert order.status == "FILLED"
        assert (await session.scalars(select(Position))).all() == []

    database_case(case)


def test_explicit_tracking_enables_management_only_for_verified_unfilled_buy():
    async def case(session, factory):
        order = pending()
        session.add(order)
        await session.commit()
        client = SimpleNamespace(get_order=AsyncMock(return_value=remote()))
        await track_order(client, session, order, 0.15, 0.3)
        assert order.purpose == "open"
        assert order.stop_loss == 0.15 and order.take_profit == 0.3
        client.get_order.return_value = remote(status="MATCHED", size_matched="5")
        await check_pending_orders(client, session)
        position = (await session.scalars(select(Position))).one()
        assert position.shares == 5 and position.stop_loss == 0.15

    database_case(case)


@pytest.mark.parametrize(
    "response",
    [
        None,
        remote(size_matched="1"),
        remote(status="CANCELLED"),
        {"status": "LIVE"},
        remote(size_matched=None, filled_size="1"),
    ],
)
def test_tracking_rejects_unverified_partial_and_cancelled_orders(response):
    async def case(session, factory):
        order = pending()
        session.add(order)
        await session.commit()
        client = SimpleNamespace(get_order=AsyncMock(return_value=response))
        with pytest.raises(HTTPException) as exc:
            await track_order(client, session, order, 0.2, 0.5)
        assert exc.value.status_code == 409
        assert order.purpose == "unmanaged"

    database_case(case)


def test_restart_recovery_does_not_adopt_previously_unmanaged_fills(monkeypatch):
    async def case(session, factory):
        session.add(pending(status="FILLED"))
        await session.commit()
        monkeypatch.setattr(manager, "reconcile_positions", AsyncMock())
        monkeypatch.setattr(manager, "recover_positions", AsyncMock(return_value=[SimpleNamespace(token_id="token-1")]))
        monkeypatch.setattr(manager, "monitor_loop", lambda *args: asyncio.sleep(100))
        client = SimpleNamespace(list_open_orders=AsyncMock(return_value=[]))
        monitor = manager.MonitorManager(client, factory)
        await monitor.start()
        await monitor.stop()
        assert (await session.scalars(select(Position))).all() == []

    database_case(case)


@pytest.mark.parametrize("price,size", [(0.415, 5), (0.4, 4), (0, 5), (1, 5), (float("nan"), 5), (0.4, 5.0000001)])
def test_invalid_limit_orders_are_rejected(price, size):
    with pytest.raises(HTTPException) as exc:
        validate_limit_order(price, size, {"tick_size": "0.01", "min_order_size": "5"})
    assert exc.value.status_code == 422


def test_decimal_price_multiples_are_accepted():
    validate_limit_order(0.29, 5, {"tick_size": "0.01", "min_order_size": "5"})
    validate_limit_order(0.1234, 5, {"tick_size": "0.0001", "min_order_size": None})


def test_rules_use_bundled_metadata_and_fall_back_to_token_tick():
    async def run():
        client = SimpleNamespace(
            clob_info=AsyncMock(return_value={"minimum_tick_size": "0.01", "minimum_order_size": 5}),
            tick_size=AsyncMock(return_value={"minimum_tick_size": "0.001"}),
        )
        rules = await get_order_rules(client, "token", "condition")
        assert rules == {"tick_size": "0.01", "min_order_size": "5"}
        client.tick_size.assert_not_awaited()
        client.clob_info.side_effect = TradingDeskError(404, "unknown")
        assert (await get_order_rules(client, "token", "condition"))["tick_size"] == "0.001"
        client.tick_size.return_value = {"unexpected": "value"}
        with pytest.raises(TradingDeskError):
            await get_order_rules(client, "token")

    asyncio.run(run())


def test_bad_replacement_does_not_cancel_original(monkeypatch):
    monkeypatch.setattr(safety, "get_settings", lambda: SimpleNamespace(live_trading="1"))

    async def case(session, factory):
        order = pending(purpose="open")
        session.add(order)
        await session.commit()
        client = SimpleNamespace(
            clob_info=AsyncMock(return_value={"tick_size": "0.01"}),
            cancel_order=AsyncMock(),
            place_limit_order=AsyncMock(),
        )
        with pytest.raises(HTTPException):
            await edit_pending_order(client, session, order, price=0.415)
        client.cancel_order.assert_not_awaited()
        client.place_limit_order.assert_not_awaited()
        assert order.status == "OPEN"

    database_case(case)


@pytest.mark.parametrize(
    "method,args",
    [
        ("place_market_order", ("token", "sell", 5)),
        ("place_limit_order", ("token", "buy", 0.4, 5)),
        ("cancel_order", ("order",)),
        ("cancel_batch", (["order"],)),
        ("cancel_all", ()),
        ("cancel_market", ("condition",)),
    ],
)
def test_disabled_client_blocks_all_order_writes_without_network(monkeypatch, method, args):
    monkeypatch.setattr(safety, "get_settings", lambda: SimpleNamespace(live_trading="0"))

    async def run():
        client = TradingDeskClient("http://test", token="fake")
        client._request = AsyncMock()
        try:
            with pytest.raises(HTTPException) as exc:
                await getattr(client, method)(*args)
            assert exc.value.status_code == 403
            client._request.assert_not_awaited()
        finally:
            await client.aclose()

    asyncio.run(run())


def test_enabled_client_validates_before_submitting_limit(monkeypatch):
    monkeypatch.setattr(safety, "get_settings", lambda: SimpleNamespace(live_trading="1"))

    async def run():
        client = TradingDeskClient("http://test", token="fake")

        async def request(method, path, **kwargs):
            if "tick-size" in path:
                return {"minimum_tick_size": "0.01"}
            return {"clob_order_id": "new"}

        client._request = AsyncMock(side_effect=request)
        try:
            with pytest.raises(HTTPException):
                await client.place_limit_order("token", "buy", 0.415, 5)
            assert all(call.args[0] != "POST" for call in client._request.await_args_list)
            assert (await client.place_limit_order("token", "buy", 0.41, 5))["clob_order_id"] == "new"
        finally:
            await client.aclose()

    asyncio.run(run())


@pytest.mark.parametrize("live", ["0", "1"])
def test_monitor_live_gate_before_cancelling_resting_exit(monkeypatch, live):
    monkeypatch.setattr(safety, "get_settings", lambda: SimpleNamespace(live_trading=live))
    monkeypatch.setattr(loop, "_fetch_price_and_metadata", AsyncMock(return_value=(0.2, {})))
    monkeypatch.setattr(loop, "fetch_price_and_metadata", AsyncMock(return_value=(0.2, {})))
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
            close_by=datetime.now(UTC) - timedelta(minutes=1),
        )
        session.add(position)
        await session.commit()
        session.add(pending(side="sell", purpose="exit", position_id=position.id))
        await session.commit()
        client = SimpleNamespace(
            list_open_orders=AsyncMock(return_value=[]),
            get_order=AsyncMock(return_value=remote()),
            cancel_order=AsyncMock(return_value={"canceled": ["order-1"]}),
            place_market_order=AsyncMock(return_value={}),
        )
        broadcaster = SimpleNamespace(broadcast=AsyncMock())
        await loop.run_monitor_cycle(client, session, broadcaster)
        if live == "0":
            client.cancel_order.assert_not_awaited()
            client.place_market_order.assert_not_awaited()
            assert position.status == "OPEN"
            assert "paused" in broadcaster.broadcast.call_args.args[0]["positions"][0]["status"]
        else:
            client.cancel_order.assert_awaited_once()
            client.place_market_order.assert_awaited_once()
            assert position.status == "CLOSED_STOP"
        broadcaster.broadcast.assert_awaited_once()

    database_case(case)
