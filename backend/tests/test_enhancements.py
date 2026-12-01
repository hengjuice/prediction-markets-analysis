import asyncio
import json
import sqlite3
import time
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import HTTPException

from app.api.trading_tools import CashFlow, Watch, add_cash_flow, alerts, performance, set_watch
from app.backup_database import backup
from app.clients.trading_desk_client import TradingDeskClient, TradingDeskError
from app.db.models import OrderSubmission, Position, StrategyConfig
from app.monitor.watch_worker import WatchWorker
from app.services.execution_preview import preview, walk_book
from app.services.market_stream import update_prices
from app.services.submission_intents import execute_submission
from app.services.trading_controls import check_order
from tests.test_trading_features import database_case


def source():
    return SimpleNamespace(
        email="test@example.com",
        _ledger_base_url="http://test",
        orderbook=AsyncMock(
            return_value={
                "asks": [{"price": ".5", "size": "10"}, {"price": ".6", "size": "10"}],
                "bids": [{"price": ".49", "size": "20"}],
            }
        ),
        fee_rate=AsyncMock(return_value={"fee_rate": ".07", "fee_exponent": 1}),
        balance=AsyncMock(return_value={"balance": "100"}),
    )


def test_depth_walk_buy_dollars_and_sell_shares():
    book = {
        "asks": [{"price": ".6", "size": "10"}, {"price": ".5", "size": "2"}],
        "bids": [{"price": ".4", "size": "4"}, {"price": ".5", "size": "2"}],
    }
    shares, value, complete, _ = walk_book(book, "buy", 4)
    assert complete and shares == 7 and value == 4
    shares, value, complete, _ = walk_book(book, "sell", 4)
    assert complete and shares == 4 and value == Decimal("1.8")
    assert not walk_book(book, "sell", 100)[2]


def test_fee_estimate_uses_every_consumed_level_and_signed_cash():
    async def run():
        client = source()
        result = await preview(client, "token", "buy", 8)
        assert result["complete"] and result["shares"] == 15
        assert result["estimated_fee"] == pytest.approx(10 * 0.07 * 0.5 * 0.5 + 5 * 0.07 * 0.6 * 0.4)
        assert result["total"] == pytest.approx(8 + result["estimated_fee"])
        result = await preview(client, "token", "sell", 2)
        assert result["total"] == pytest.approx(0.98 - result["estimated_fee"])

    asyncio.run(run())


@pytest.mark.parametrize("data", [{}, {"fee_rate": "NaN"}, {"fee_rate": None}, {"fee_rate": "-1"}])
def test_unknown_fee_never_becomes_zero(data):
    async def run():
        client = source()
        client.fee_rate.return_value = data
        result = await preview(client, "token", "buy", 2)
        assert result["estimated_fee"] is None and result["total"] is None

    asyncio.run(run())


def test_zero_fee_market_and_insufficient_depth_are_distinguished():
    async def run():
        client = source()
        client.fee_rate.return_value = {"fee_rate": 0}
        assert (await preview(client, "token", "buy", 2))["estimated_fee"] == 0
        result = await preview(client, "token", "buy", 100)
        assert not result["complete"] and result["total"] is None

    asyncio.run(run())


@pytest.mark.parametrize(
    "policy,body,message",
    [
        ({"paused_buys": True}, {"side": "buy", "amount": 1}, "paused"),
        ({"enabled": True, "max_order_value": 1}, {"side": "buy", "amount": 2}, "Order value"),
        ({"enabled": True, "max_total_exposure": 1}, {"side": "buy", "amount": 2}, "exposure"),
        ({"enabled": True, "max_daily_loss": 5}, {"side": "buy", "amount": 2}, "daily PnL"),
        ({"enabled": True, "max_spread": 0.001}, {"side": "buy", "amount": 2}, "Spread"),
    ],
)
def test_shared_risk_rejects_before_exchange_write(policy, body, message):
    async def case(session, factory):
        session.add(StrategyConfig(strategy_key="risk_policy", config_json=policy))
        await session.commit()
        row = OrderSubmission(
            request_id="test-request",
            operation="open",
            fingerprint="x",
            request_json={},
            status="CHECKING",
            exchange_requests_json=[],
        )
        session.add(row)
        await session.commit()
        with pytest.raises(HTTPException, match=message):
            await check_order(source(), session, row, "/v1/orders/market", {"token_id": "token", **body})

    database_case(case)


def test_pause_does_not_block_risk_reducing_sells():
    async def case(session, factory):
        session.add(StrategyConfig(strategy_key="risk_policy", config_json={"paused_buys": True}))
        await session.commit()
        row = SimpleNamespace(request_json={})
        await check_order(
            source(), session, row, "/v1/orders/market", {"token_id": "token", "side": "sell", "amount": 2}
        )

    database_case(case)


def test_ticket_tolerance_is_rechecked_from_fresh_depth():
    async def case(session, factory):
        row = SimpleNamespace(request_json={"max_slippage": 0.01})
        with pytest.raises(HTTPException, match="slippage"):
            await check_order(
                source(), session, row, "/v1/orders/market", {"token_id": "token", "side": "buy", "amount": 8}
            )

    database_case(case)


def test_unknown_submission_blocks_more_buys_when_risk_checks_enabled():
    async def case(session, factory):
        session.add(StrategyConfig(strategy_key="risk_policy", config_json={"enabled": True}))
        session.add(
            OrderSubmission(
                request_id="older-request", operation="open", fingerprint="x", request_json={}, status="UNCERTAIN"
            )
        )
        await session.commit()
        row = SimpleNamespace(request_id="new-request", request_json={}, exchange_requests_json=[])
        with pytest.raises(HTTPException, match="uncertain"):
            await check_order(
                source(), session, row, "/v1/orders/market", {"token_id": "token", "side": "buy", "amount": 2}
            )

    database_case(case)


def test_cash_fee_headroom_and_accepted_strategy_children_are_reserved():
    async def case(session, factory):
        session.add(StrategyConfig(strategy_key="risk_policy", config_json={"enabled": True, "max_total_exposure": 5}))
        await session.commit()
        row = SimpleNamespace(
            request_id="batch",
            request_json={},
            exchange_requests_json=[
                {"response": {"clob_order_id": "first"}, "body": {"side": "buy", "token_id": "other", "amount": "4"}}
            ],
        )
        with pytest.raises(HTTPException, match="exposure"):
            await check_order(
                source(), session, row, "/v1/orders/market", {"token_id": "token", "side": "buy", "amount": 2}
            )
        row.exchange_requests_json = []
        client = source()
        client.balance.return_value = {"balance": "2"}
        with pytest.raises(HTTPException, match="cash"):
            await check_order(
                client, session, row, "/v1/orders/market", {"token_id": "token", "side": "buy", "amount": 2}
            )

    database_case(case)


def test_stream_rejects_wrong_token_old_events_and_applies_book_deltas():
    stamp = str(int(time.time() * 1000))
    state = {"token_id": "token", "best_bid": None, "best_ask": None}
    event = {
        "event_type": "book",
        "asset_id": "token",
        "timestamp": stamp,
        "bids": [{"price": ".4", "size": "10"}],
        "asks": [{"price": ".5", "size": "20"}],
    }
    current = update_prices(state, event, "token")
    assert current["best_bid"] == 0.4 and current["best_ask"] == 0.5
    assert update_prices(current, {**event, "asset_id": "other"}, "token") == current
    assert update_prices(current, {**event, "timestamp": "100"}, "token") == current
    current = update_prices(
        current,
        {
            "event_type": "price_change",
            "timestamp": stamp,
            "price_changes": [{"asset_id": "token", "best_bid": ".45", "best_ask": ".51"}],
        },
        "token",
    )
    assert current["best_bid"] == 0.45 and current["best_ask"] == 0.51


def test_watch_alerts_persist_and_deduplicate_until_condition_rearms():
    async def case(session, factory):
        client = source()
        client.last_trade_price = AsyncMock(return_value={"price": ".6"})
        await set_watch(Watch(token_id="token", label="Watch", above=0.5), session, client)
        worker = WatchWorker(client, factory)
        await worker.check(session)
        await worker.check(session)
        assert len(await alerts(session, client)) == 1
        client.last_trade_price.return_value = {"price": ".4"}
        await worker.check(session)
        client.last_trade_price.return_value = {"price": ".6"}
        await worker.check(session)
        assert len(await alerts(session, client)) == 2

    database_case(case)


def test_manual_cash_journal_is_idempotent_and_does_not_change_trade_pnl():
    async def case(session, factory):
        client = source()
        body = CashFlow(reference="funding-one", amount=100, note="Deposit", occurred_at=datetime.now(UTC))
        await add_cash_flow(body, session, client)
        await add_cash_flow(body, session, client)
        result = await performance(session, client)
        assert result["net_recorded_funding"] == 100 and len(result["cash_flows"]) == 1
        assert result["net_realized"] is None
        with pytest.raises(HTTPException):
            await add_cash_flow(body.model_copy(update={"amount": 200}), session, client)

    database_case(case)


def test_database_backup_is_consistent_and_does_not_overwrite(tmp_path):
    original = tmp_path / "source.sqlite3"
    target = tmp_path / "copy.sqlite3"
    with sqlite3.connect(original) as conn:
        conn.execute("create table data (value int)")
        conn.execute("insert into data values (42)")
    backup(original, target)
    with sqlite3.connect(target) as conn:
        assert conn.execute("select value from data").fetchone()[0] == 42
    with pytest.raises(ValueError):
        backup(original, target)


def test_read_retries_never_retry_a_write(monkeypatch):
    monkeypatch.setattr("app.clients.trading_desk_client.asyncio.sleep", AsyncMock())

    async def run():
        calls = []

        def handle(request):
            calls.append(request.method)
            return httpx.Response(503, json={"error": "unavailable"})

        client = TradingDeskClient("http://test", token="fake")
        await client.aclose()
        client._client = httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(handle))
        try:
            with pytest.raises(TradingDeskError):
                await client._request("GET", "/v1/test")
            assert calls == ["GET"] * 3
            calls.clear()
            with pytest.raises(TradingDeskError):
                await client._request("POST", "/v1/test", json={})
            assert calls == ["POST"]
        finally:
            await client.aclose()

    asyncio.run(run())


def test_pause_is_enforced_inside_the_durable_submission_before_any_write(monkeypatch):
    from app import safety

    monkeypatch.setattr(safety, "get_settings", lambda: SimpleNamespace(live_trading="1"))

    async def case(session, factory):
        session.add(StrategyConfig(strategy_key="risk_policy", config_json={"paused_buys": True}))
        await session.commit()
        writes = []

        def handler(request):
            if request.method == "POST":
                writes.append(request)
            return httpx.Response(200, json={"clob_order_id": "should-not-happen"})

        client = TradingDeskClient("http://test", token="fake")
        await client.aclose()
        client._client = httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(handler))
        try:

            async def send(guarded):
                await guarded.place_market_order("token", "buy", 2)
                return {"ok": True}

            with pytest.raises(HTTPException, match="paused"):
                await execute_submission(session, client, "paused-request", "open", {}, send)
            row = await session.get(OrderSubmission, "paused-request")
            assert row.status == "REJECTED" and row.exchange_requests_json == [] and writes == []
        finally:
            await client.aclose()

    database_case(case)


def test_tools_api_validates_risk_and_preview_inputs_without_live_writes():
    from fastapi import FastAPI

    from app.api.trading_tools import router
    from app.deps import get_db_session, get_trading_desk_client

    async def case(session, factory):
        app = FastAPI()
        app.include_router(router)

        async def db():
            yield session

        client = source()
        app.dependency_overrides[get_db_session] = db
        app.dependency_overrides[get_trading_desk_client] = lambda: client
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as browser:
            assert (await browser.get("/api/tools/preview?token_id=token&side=buy&amount=2")).json()["complete"]
            limit = (await browser.get("/api/tools/limit-cost?token_id=token&side=buy&price=0.5&shares=4")).json()
            assert limit["estimated_taker_fee"] == pytest.approx(0.07)
            assert limit["total_if_taker"] == pytest.approx(2.07)
            assert (await browser.get("/api/tools/preview?token_id=t&side=invalid&amount=2")).status_code == 422
            assert (await browser.put("/api/tools/risk", json={"max_order_value": -1})).status_code == 422
            assert (await browser.put("/api/tools/risk", json={"paused_buys": True})).status_code == 200
            assert (await browser.get("/api/tools/risk")).json()["paused_buys"]
            result = await browser.get("/api/tools/diagnostics")
            assert result.status_code == 200 and result.json()["account_stream"] == "not_started"

    database_case(case)


def test_account_stream_uses_events_only_to_trigger_reconciliation(monkeypatch):
    from app.services import market_stream

    settings = SimpleNamespace(
        polymarket_user_stream_enabled=True,
        polymarket_api_key="fake-key",
        polymarket_api_secret="fake-secret",
        polymarket_api_passphrase="fake-passphrase",
    )
    monkeypatch.setattr(market_stream, "get_settings", lambda: settings)

    async def run():
        ready = asyncio.Event()
        calls = []
        sent = []

        class Socket:
            def __init__(self):
                self.delivered = False

            async def send(self, value):
                sent.append(value)

            async def recv(self):
                if not self.delivered:
                    self.delivered = True
                    return json.dumps({"event_type": "trade", "status": "MATCHED", "size": "999"})
                await asyncio.Future()

        class Connection:
            async def __aenter__(self):
                return Socket()

            async def __aexit__(self, *args):
                pass

        monkeypatch.setattr(market_stream, "connect", lambda *args, **kwargs: Connection())

        def wake():
            calls.append("reconcile")
            if len(calls) == 2:
                ready.set()

        stream = market_stream.AccountStream(wake)
        await stream.start()
        try:
            await asyncio.wait_for(ready.wait(), 1)
            assert stream.status == "receiving" and stream.last_event_at
            assert json.loads(sent[0])["type"] == "user"
            assert calls == ["reconcile", "reconcile"]
        finally:
            await stream.stop()

    asyncio.run(run())


def test_stream_does_not_refresh_old_book_on_new_trade():
    stamp = int(time.time() * 1000)
    old = {"best_bid": 0.1, "best_ask": 0.9, "_timestamp": stamp / 1000 - 20, "_book_at": stamp / 1000 - 20}
    state = update_prices(
        old, {"event_type": "last_trade_price", "asset_id": "token", "price": ".5", "timestamp": str(stamp)}, "token"
    )
    assert state["last_price"] == 0.5 and state["best_bid"] is None and state["best_ask"] is None


def test_market_cap_combines_opposite_outcomes():
    async def case(session, factory):
        session.add(StrategyConfig(strategy_key="risk_policy", config_json={"enabled": True, "max_market_exposure": 5}))
        session.add(
            Position(
                token_id="opposite-outcome",
                condition_id="same-market",
                team="Other",
                question="Other",
                shares=10,
                entry_price=0.4,
                status="OPEN",
            )
        )
        await session.commit()
        client = source()
        client.fee_rate.return_value = {"fee_rate": ".07", "condition_id": "same-market"}
        row = SimpleNamespace(request_id="new-request", request_json={}, exchange_requests_json=[])
        with pytest.raises(HTTPException, match="Market exposure"):
            await check_order(
                client, session, row, "/v1/orders/market", {"token_id": "token", "side": "buy", "amount": 2}
            )

    database_case(case)
