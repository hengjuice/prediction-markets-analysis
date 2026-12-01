import asyncio
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app import safety
from app.clients.trading_desk_client import TradingDeskError
from app.db.models import PendingOrder, Position
from app.schemas.position import OpenPositionRequest
from app.services.order_lock import order_state_lock
from app.services.order_submission import dollar_shares, sell_holdings, submit_sell
from app.services.pending_orders import cancel_pending_order, check_pending_orders
from tests.test_trading_features import database_case, pending, remote


def ticket(**overrides):
    return OpenPositionRequest(
        **{
            "request_id": "test-request-123",
            "side": "sell",
            "condition_id": "condition-1",
            "token_id": "token-1",
            "question": "Will it win?",
            "outcome": "Yes",
            "order_type": "limit",
            "shares": 2,
            "limit_price": 0.4,
            "confirm": True,
            **overrides,
        }
    )


def client():
    return SimpleNamespace(
        balance_sync=AsyncMock(),
        balance=AsyncMock(return_value={"balance": "10"}),
        list_open_orders=AsyncMock(return_value=[]),
        clob_info=AsyncMock(return_value={"tick_size": "0.01"}),
        market_detail=AsyncMock(return_value={"closed": False}),
        place_limit_order=AsyncMock(return_value={"clob_order_id": "sell-new"}),
        place_market_order=AsyncMock(return_value={"clob_order_id": "market-new"}),
        price_estimate=AsyncMock(return_value={"price": "0.4"}),
        orderbook=AsyncMock(return_value={"bids": [{"price": "0.4"}]}),
        get_order=AsyncMock(return_value=remote()),
        cancel_order=AsyncMock(return_value={"canceled": ["order-1"]}),
    )


def position(shares=5):
    return Position(
        token_id="token-1", team="Team", question="Will it win?", entry_price=0.3, shares=shares, status="OPEN"
    )


@pytest.fixture(autouse=True)
def enabled(monkeypatch):
    monkeypatch.setattr(safety, "get_settings", lambda: SimpleNamespace(live_trading="1"))


@pytest.mark.parametrize("amount,price,expected", [(10, 0.4, 25), (1, 0.3, 3.333333), (0.01, 0.99, 0.010101)])
def test_dollars_convert_without_exceeding_order_value(amount, price, expected):
    size = dollar_shares(amount, price)
    assert size == expected
    assert Decimal(str(size)) * Decimal(str(price)) <= Decimal(str(amount))


@pytest.mark.parametrize(
    "values",
    [
        {"stake": 10, "shares": None},
        {"shares": 25},
    ],
)
def test_limit_ticket_accepts_dollars_or_shares(values):
    body = ticket(**values)
    assert body.side == "sell"


def test_sizing_rejects_both_or_neither_and_unknown_side():
    for values in ({"shares": 1, "stake": 1}, {"shares": None}, {"side": "short"}, {"shares": float("inf")}):
        with pytest.raises(ValueError):
            ticket(**values)


def test_sell_holdings_subtracts_remaining_exchange_sell_reservations():
    async def run():
        c = client()
        c.list_open_orders.return_value = [remote(side="SELL", original_size="8", size_matched="3"), remote(side="BUY")]
        assert await sell_holdings(c, "token-1") == {"total_shares": 10, "reserved_shares": 5, "available_shares": 5}

    asyncio.run(run())


def test_unknown_reservations_fail_closed():
    async def run():
        c = client()
        c.list_open_orders.return_value = [{"side": "SELL", "size": "5"}]
        with pytest.raises(TradingDeskError):
            await sell_holdings(c, "token-1")

    asyncio.run(run())


def test_market_partial_sell_keeps_remainder_managed():
    async def case(session, factory):
        p = position()
        session.add(p)
        await session.commit()
        c = client()
        result = await submit_sell(c, session, ticket(order_type="market"))
        assert result["pending"] is False
        assert p.shares == 3 and p.status == "OPEN"
        c.place_market_order.assert_awaited_once()
        assert c.place_market_order.call_args.args == ("token-1", "sell", 2)

    database_case(case)


def test_full_market_sell_closes_managed_position():
    async def case(session, factory):
        p = position()
        session.add(p)
        await session.commit()
        await submit_sell(client(), session, ticket(order_type="market", shares=5))
        assert p.shares == 0 and p.status == "CLOSED_MANUAL"

    database_case(case)


@pytest.mark.parametrize("order_type", ["market", "limit"])
def test_oversell_is_rejected_before_any_order(order_type):
    async def case(session, factory):
        c = client()
        c.list_open_orders.return_value = [remote(side="SELL", original_size="9")]
        with pytest.raises(HTTPException) as exc:
            await submit_sell(c, session, ticket(order_type=order_type, shares=2))
        assert exc.value.status_code == 409
        c.place_market_order.assert_not_awaited()
        c.place_limit_order.assert_not_awaited()

    database_case(case)


def test_untracked_owned_shares_can_be_sold_without_enabling_automatic_exits():
    async def case(session, factory):
        c = client()
        result = await submit_sell(c, session, ticket(stake=1, shares=None))
        assert result["size"] == 2.5
        order = (await session.scalars(select(PendingOrder))).one()
        assert order.purpose == "unmanaged"
        assert (await session.scalars(select(Position))).all() == []

    database_case(case)


def test_partial_limit_sell_fill_decrements_only_sold_shares_and_is_idempotent():
    async def case(session, factory):
        p = position()
        session.add(p)
        await session.commit()
        c = client()
        await submit_sell(c, session, ticket())
        c.get_order.return_value = remote(id="sell-new", side="SELL", status="MATCHED", size_matched="2")
        await check_pending_orders(c, session)
        await check_pending_orders(c, session)
        assert p.shares == 3 and p.status == "OPEN"
        order = (await session.scalars(select(PendingOrder))).one()
        assert order.status == "FILLED" and order.filled_size == 2

    database_case(case)


def test_incremental_buy_fills_are_applied_once_including_cancelled_partial():
    async def case(session, factory):
        order = pending(purpose="open", strategy="managed_manual")
        session.add(order)
        await session.commit()
        c = client()
        c.get_order.return_value = remote(size_matched="2")
        await check_pending_orders(c, session)
        await check_pending_orders(c, session)
        p = (await session.scalars(select(Position))).one()
        assert p.shares == 2
        c.get_order.return_value = remote(size_matched="3")
        await check_pending_orders(c, session)
        assert p.shares == 3
        c.get_order.return_value = remote(status="CANCELLED", size_matched="4")
        await check_pending_orders(c, session)
        assert p.shares == 4 and order.filled_size == 4 and order.status == "CANCELLED"

    database_case(case)


def test_cancellation_accounts_for_fill_that_arrived_during_cancel():
    async def case(session, factory):
        p = position()
        session.add(p)
        await session.commit()
        order = pending(side="sell", purpose="exit", position_id=p.id)
        session.add(order)
        await session.commit()
        c = client()
        c.get_order.return_value = remote(side="SELL", status="CANCELLED", size_matched="2")
        async with order_state_lock:
            await cancel_pending_order(c, session, order)
        assert order.status == "CANCELLED" and order.filled_size == 2
        assert p.shares == 3 and p.status == "OPEN"

    database_case(case)


def test_dollar_sized_market_sell_uses_live_bid():
    async def case(session, factory):
        c = client()
        result = await submit_sell(c, session, ticket(order_type="market", shares=None, stake=1))
        assert result["size"] == 2.5
        assert c.place_market_order.call_args.args == ("token-1", "sell", 2.5)

    database_case(case)


def test_unverified_cancellation_never_reuses_shares():
    async def case(session, factory):
        order = pending()
        session.add(order)
        await session.commit()
        c = client()
        c.get_order.return_value = None
        with pytest.raises(TradingDeskError):
            async with order_state_lock:
                await cancel_pending_order(c, session, order)
        assert order.status == "OPEN"

    database_case(case)
