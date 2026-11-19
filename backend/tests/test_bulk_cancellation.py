import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import safety
from app.api.connection import trading_desk_status
from app.api.pending_orders import router as pending_router
from app.clients.trading_desk_client import TradingDeskError
from app.db.models import PendingOrder, Position
from app.deps import get_db_session, get_trading_desk_client
from app.services.bulk_cancellation import cancel_market_orders, cancel_selected_orders
from tests.test_trading_features import database_case, pending, remote


@pytest.fixture(autouse=True)
def enabled(monkeypatch):
    monkeypatch.setattr(safety, "get_settings", lambda: SimpleNamespace(live_trading="1"))


def client():
    return SimpleNamespace(
        cancel_batch=AsyncMock(return_value={"canceled": ["order-1"]}),
        cancel_market=AsyncMock(return_value={"canceled": ["order-1"]}),
        list_open_orders=AsyncMock(return_value=[]),
        get_order=AsyncMock(return_value=remote(status="CANCELLED")),
        health=AsyncMock(return_value={"status": "ok"}),
    )


def test_batch_reports_individual_failures_and_reconciles_partial_sells():
    async def case(session, factory):
        p = Position(token_id="token-1", team="Team", question="Question", entry_price=0.3, shares=5, status="OPEN")
        session.add(p)
        await session.commit()
        a = pending(side="sell", purpose="exit", position_id=p.id)
        b = pending(clob_order_id="order-2", token_id="token-2")
        session.add_all([a, b])
        await session.commit()
        c = client()
        c.cancel_batch.return_value = {"canceled": ["order-1"], "not_canceled": {"order-2": "Still matching"}}

        async def state(order_id):
            return (
                remote(status="CANCELLED", size_matched="2")
                if order_id == "order-1"
                else remote(id="order-2", size_matched="1")
            )

        c.get_order.side_effect = state
        result = await cancel_selected_orders(c, session, [a.id, b.id, a.id], True)
        c.cancel_batch.assert_awaited_once_with(["order-1", "order-2"])
        assert result["counts"]["cancelled"] == 1 and result["counts"]["not_cancelled"] == 1
        assert p.shares == 3 and p.status == "OPEN"
        assert a.status == "CANCELLED" and a.filled_size == 2
        assert b.status == "OPEN" and b.filled_size == 1
        assert result["results"][0]["additional_filled_size"] == 2

    database_case(case)


@pytest.mark.parametrize(
    "state", [None, {}, {"status": "CANCELLED"}, remote(size_matched="bad"), remote(size_matched="NaN")]
)
def test_unknown_final_fill_state_does_not_fake_cancellation(state):
    async def case(session, factory):
        a = pending()
        session.add(a)
        await session.commit()
        c = client()
        c.get_order.return_value = state
        result = await cancel_selected_orders(c, session, [a.id], True)
        assert result["counts"]["unconfirmed"] == 1
        assert a.status == "OPEN" and a.filled_size == 0

    database_case(case)


def test_fill_before_cancel_is_reported_as_filled_and_not_cancelled():
    async def case(session, factory):
        a = pending(purpose="open")
        session.add(a)
        await session.commit()
        c = client()
        c.cancel_batch.return_value = {"not_canceled": {"order-1": "Already filled"}}
        c.get_order.return_value = remote(status="MATCHED", size_matched="5")
        result = await cancel_selected_orders(c, session, [a.id], True)
        assert result["counts"]["filled"] == 1 and result["counts"]["cancelled"] == 0
        assert (await session.scalars(select(Position))).one().shares == 5

    database_case(case)


def test_request_timeout_still_checks_final_states_without_retrying_cancellation():
    async def case(session, factory):
        a = pending()
        session.add(a)
        await session.commit()
        c = client()
        c.cancel_batch.side_effect = httpx.ReadTimeout("timeout")
        result = await cancel_selected_orders(c, session, [a.id], True)
        assert result["warning"] is not None
        assert result["counts"]["cancelled"] == 1
        c.cancel_batch.assert_awaited_once()

    database_case(case)


def test_missing_and_closed_selections_do_not_submit_exchange_requests():
    async def case(session, factory):
        a = pending(status="FILLED", filled_size=5)
        session.add(a)
        await session.commit()
        c = client()
        result = await cancel_selected_orders(c, session, [a.id, 999], True)
        assert result["counts"]["filled"] == 1 and result["counts"]["not_found"] == 1
        c.cancel_batch.assert_not_awaited()
        c.get_order.assert_not_awaited()

    database_case(case)


def test_market_scope_imports_external_orders_without_managing_them():
    async def case(session, factory):
        unrelated = pending(clob_order_id="other", condition_id="other-market")
        session.add(unrelated)
        await session.commit()
        c = client()
        c.list_open_orders.return_value = [remote()]
        result = await cancel_market_orders(c, session, "condition-1", "token-1", True)
        c.cancel_market.assert_awaited_once_with("condition-1", asset_id="token-1")
        c.list_open_orders.assert_awaited_once_with(market="condition-1", asset_id="token-1")
        imported = await session.scalar(select(PendingOrder).where(PendingOrder.clob_order_id == "order-1"))
        assert imported.purpose == "unmanaged" and imported.status == "CANCELLED"
        assert unrelated.status == "OPEN"
        assert result["counts"]["cancelled"] == 1
        assert (await session.scalars(select(Position))).all() == []

    database_case(case)


@pytest.mark.parametrize("outside", [remote(market="other"), remote(asset_id="other"), remote(price="bad")])
def test_unverified_market_scope_prevents_cancellation(outside):
    async def case(session, factory):
        c = client()
        c.list_open_orders.return_value = [outside]
        with pytest.raises(ValueError):
            await cancel_market_orders(c, session, "condition-1", "token-1", True)
        c.cancel_market.assert_not_awaited()

    database_case(case)


@pytest.mark.parametrize("live,confirm,code", [("0", True, 403), ("1", False, 400)])
def test_bulk_routes_require_live_setting_and_confirmation(monkeypatch, live, confirm, code):
    monkeypatch.setattr(safety, "get_settings", lambda: SimpleNamespace(live_trading=live))
    app = FastAPI()
    app.include_router(pending_router)
    c = client()
    app.dependency_overrides[get_trading_desk_client] = lambda: c
    app.dependency_overrides[get_db_session] = lambda: None
    with TestClient(app) as browser:
        for route, payload in [("cancel-selected", {"order_ids": [1]}), ("cancel-market", {"market": "condition-1"})]:
            response = browser.post("/api/pending-orders/" + route, json={**payload, "confirm": confirm})
            assert response.status_code == code
    c.cancel_batch.assert_not_awaited()
    c.cancel_market.assert_not_awaited()
    c.list_open_orders.assert_not_awaited()


def test_bad_selections_are_rejected_by_schema():
    app = FastAPI()
    app.include_router(pending_router)
    app.dependency_overrides[get_trading_desk_client] = lambda: client()
    app.dependency_overrides[get_db_session] = lambda: None
    with TestClient(app) as browser:
        for ids in ([], [-1], list(range(1, 102))):
            assert (
                browser.post(
                    "/api/pending-orders/cancel-selected", json={"order_ids": ids, "confirm": True}
                ).status_code
                == 422
            )


@pytest.mark.parametrize(
    "upstream,expected", [({"status": "ok"}, "online"), ({"status": "degraded"}, "degraded"), (None, "degraded")]
)
def test_upstream_status_is_independent_and_does_not_expose_raw_payload(upstream, expected):
    c = client()
    c.health.return_value = upstream
    result = asyncio.run(trading_desk_status(c))
    assert result["status"] == expected
    assert result["latency_ms"] >= 0 and result["checked_at"].endswith("+00:00")
    assert set(result) == {"status", "latency_ms", "checked_at"}


@pytest.mark.parametrize("error", [TradingDeskError(503, "offline"), httpx.ConnectError("offline"), TimeoutError()])
def test_upstream_failure_returns_offline_instead_of_breaking_dashboard(error):
    c = client()
    c.health.side_effect = error
    result = asyncio.run(trading_desk_status(c))
    assert result["status"] == "offline"


def test_slow_verification_is_bounded_and_leaves_order_unconfirmed(monkeypatch):
    from app.services import bulk_cancellation

    original_wait = asyncio.wait

    async def short_wait(tasks, timeout):
        assert timeout == 5
        return await original_wait(tasks, timeout=0.01)

    monkeypatch.setattr(bulk_cancellation.asyncio, "wait", short_wait)

    async def case(session, factory):
        a = pending()
        session.add(a)
        await session.commit()
        c = client()

        async def slow_read(order_id):
            await asyncio.sleep(30)

        c.get_order.side_effect = slow_read
        result = await cancel_selected_orders(c, session, [a.id], True)
        assert result["counts"]["unconfirmed"] == 1
        assert a.status == "OPEN"

    database_case(case)
