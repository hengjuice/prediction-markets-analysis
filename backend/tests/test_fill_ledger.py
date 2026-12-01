from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from app.db.models import ExecutionFill, FillSyncState, OrderSubmission, Position
from app.services.execution_accounting import (
    apply_confirmed_accounting,
    closed_execution_rows,
    execution_report,
    inventory_cycles,
)
from app.services.fill_ledger import account_key, cached_fills, history_status, normalize_page, sync_fill_page
from app.services.pending_orders import apply_order_fill
from tests.test_trading_features import database_case, pending


def trade(**overrides):
    return dict(
        id="t1",
        taker_order_id="order-1",
        asset_id="token-1",
        market="market-1",
        side="BUY",
        size="2",
        price=".4",
        status="CONFIRMED",
        match_time="1700000000",
        outcome="Yes",
        trader_side="TAKER",
        fee=".02",
        fee_source="settlement",
        **overrides,
    )


def changed(**overrides):
    return {**trade(), **overrides}


def client_for(*pages, email="one@example.com"):
    return SimpleNamespace(
        email=email,
        _ledger_base_url="https://test.example",
        trade_history=AsyncMock(side_effect=list(pages)),
        place_market_order=AsyncMock(),
        cancel_order=AsyncMock(),
    )


def fill(**overrides):
    values = normalize_page([changed(**overrides)], "account", set(), [])[0]
    return ExecutionFill(**values[0])


def test_taker_price_size_fee_and_stable_identity():
    a, skipped, _ = normalize_page([trade(), trade()], "account", set(), [])
    assert skipped == 0 and len(a) == 2
    assert a[0]["fill_key"] == a[1]["fill_key"]
    assert a[0]["price"] == "0.4" and a[0]["fee"] == "0.02"


def test_maker_uses_own_leg_not_taker_side_token_size_or_price():
    leg = dict(
        order_id="mine",
        owner="me",
        maker_address="wallet",
        matched_amount="3",
        price=".7",
        asset_id="other-token",
        side="SELL",
        outcome="No",
    )
    a, skipped, identities = normalize_page(
        [changed(trader_side="MAKER", size="100", maker_orders=[leg])], "account", set(), []
    )
    assert skipped == 0 and len(identities) == 2
    assert len(a) == 1 and a[0]["order_id"] == "mine"
    assert a[0]["size"] == "3" and a[0]["side"] == "SELL" and a[0]["token_id"] == "other-token"
    assert a[0]["price"] == "0.7"


def test_maker_multiple_legs_requires_identity_and_allocates_fee_exactly():
    own = dict(order_id="mine", owner="me", matched_amount="2", price=".5", asset_id="token", side="BUY")
    own2 = {**own, "order_id": "mine2", "matched_amount": "1"}
    other = {**own, "order_id": "theirs", "owner": "them", "matched_amount": "100"}
    raw = changed(trader_side="MAKER", fee=".03", maker_orders=[own, own2, other])
    a, skipped, learned = normalize_page([raw], "account", {"mine"}, [])
    assert skipped == 0 and {r["order_id"] for r in a} == {"mine", "mine2"}
    assert sum(Decimal(r["fee"]) for r in a) == Decimal(".03")
    assert all(r["fee_source"] == "settlement:allocated" for r in a)
    assert len(normalize_page([raw], "account", set(), learned)[0]) == 2
    assert normalize_page([raw], "account", set(), [])[1] == 1


@pytest.mark.parametrize(
    "overrides",
    [
        dict(size="NaN"),
        dict(price="Infinity"),
        dict(price="1.1"),
        dict(size="0"),
        dict(side="INVALID"),
        dict(id=None),
        dict(match_time=None),
        dict(trader_side="UNKNOWN"),
    ],
)
def test_invalid_confirmed_records_are_visible_as_skipped(overrides):
    rows, skipped, _ = normalize_page([changed(**overrides)], "account", set(), [])
    assert rows == [] and skipped == 1


@pytest.mark.parametrize("overrides", [dict(fee=None), dict(fee="1", fee_source="estimated")])
def test_unknown_fee_is_not_zero(overrides):
    rows, skipped, _ = normalize_page([changed(**overrides)], "account", set(), [])
    assert skipped == 0 and rows[0]["fee"] is None


def test_unconfirmed_records_are_not_executions():
    assert normalize_page([changed(status="MATCHED")], "account", set(), [])[0] == []


def test_pagination_restart_overlap_terminal_cursor_and_account_isolation():
    async def case(session, factory):
        client = client_for(
            {"trades": [trade()], "next_cursor": "page2"},
            {"trades": [trade(), changed(id="t2", size="3")], "next_cursor": "LTE="},
        )
        assert await sync_fill_page(client, session) == "SCANNING"
        assert not (await history_status(client, session))["history_complete"]
        # A fresh session represents a process restart at the persisted page checkpoint.
        async with factory() as resumed:
            assert await sync_fill_page(client, resumed) == "IDLE"
            assert (await history_status(client, resumed))["history_complete"]
            assert len(await cached_fills(client, resumed)) == 2
            other = client_for(email="other@example.com")
            assert await cached_fills(other, resumed) == []
        assert client.trade_history.call_args_list[1].kwargs == {"next_cursor": "page2"}
        client.place_market_order.assert_not_called()
        client.cancel_order.assert_not_called()

    database_case(case)


@pytest.mark.parametrize("bad", [None, {"trades": None}, {"trades": [], "next_cursor": 123}, TimeoutError()])
def test_failed_page_keeps_committed_fills_and_retry_checkpoint(bad):
    async def case(session, factory):
        client = client_for({"trades": [trade()], "next_cursor": "page2"}, bad, {"trades": [], "next_cursor": "LTE="})
        await sync_fill_page(client, session)
        assert await sync_fill_page(client, session) == "ERROR"
        assert len(await cached_fills(client, session)) == 1
        assert not (await history_status(client, session))["history_complete"]
        state = await session.get(FillSyncState, account_key(client))
        assert state.next_cursor == "page2"
        assert await sync_fill_page(client, session) == "IDLE"

    database_case(case)


def test_repeating_cursor_fails_and_restarts_without_losing_cache():
    async def case(session, factory):
        client = client_for(
            {"trades": [trade()], "next_cursor": "page2"},
            {"trades": [], "next_cursor": "page2"},
            {"trades": [trade()], "next_cursor": "LTE="},
        )
        await sync_fill_page(client, session)
        assert await sync_fill_page(client, session) == "ERROR"
        assert (await session.get(FillSyncState, account_key(client))).next_cursor is None
        assert await sync_fill_page(client, session) == "IDLE"
        assert len(await cached_fills(client, session)) == 1
        assert client.trade_history.call_args_list[2].kwargs == {}

    database_case(case)


def test_fee_upgrade_duplicates_and_pending_to_confirmed_transition():
    async def case(session, factory):
        client = client_for(
            *(
                {"trades": rows, "next_cursor": "LTE="}
                for rows in [[changed(status="MATCHED")], [changed(fee=None)], [trade(), trade()], [changed(fee=None)]]
            )
        )
        for expected in [0, 1, 1, 1]:
            await sync_fill_page(client, session, force=True)
            assert len(await cached_fills(client, session)) == expected
        row = (await cached_fills(client, session))[0]
        assert Decimal(row.fee) == Decimal(".02")
        assert row.fee_source == "settlement"

    database_case(case)


def test_partial_sell_average_cost_fees_and_reentry_cycles():
    rows = [
        fill(),
        fill(id="t2", taker_order_id="order2", size="3", price=".6", match_time="1700000001", fee=".03"),
        fill(id="t3", taker_order_id="sell", side="SELL", size="2", price=".7", match_time="1700000002", fee=".02"),
    ]
    cycle = inventory_cycles(rows)[0]
    assert cycle["quantity"] == 3 and cycle["cost"] == Decimal("1.56")
    assert cycle["entry_fees"] == Decimal(".03")
    assert cycle["gross_realized"] == Decimal(".36")
    assert cycle["net_realized"] == Decimal(".32")
    rows += [
        fill(id="t4", side="SELL", size="3", price=".8", match_time="1700000003", fee=".03"),
        fill(id="t5", size="1", price=".2", match_time="1700000004"),
    ]
    cycles = inventory_cycles(rows)
    assert len(cycles) == 2 and cycles[0]["quantity"] == 0 and cycles[1]["cost"] == Decimal(".2")


def test_missing_basis_missing_fees_micro_residual_and_ambiguous_time():
    assert not inventory_cycles([fill(side="SELL")])[0]["basis_complete"]
    rows = [fill(fee=None), fill(id="t2", side="SELL", size="1.999999", match_time="1700000001")]
    c = inventory_cycles(rows)[0]
    assert c["quantity"] == Decimal(".000001") and c["closed_at"] is None
    assert c["entry_fees"] is None and not c["fees_complete"]
    assert inventory_cycles([fill(), fill(id="t2", side="SELL")])[0]["time_ambiguous"]


def test_confirmed_partial_buy_corrects_price_without_double_counting_and_preserves_cancelled():
    async def case(session, factory):
        client = client_for(
            {
                "trades": [trade(), changed(id="t2", size="3", price=".6", match_time="1700000001", fee=".03")],
                "next_cursor": "LTE=",
            }
        )
        order = pending(purpose="open", strategy="managed_manual", size=10)
        session.add(order)
        await session.commit()
        # Order status already reported five shares at the limit price.
        await apply_order_fill(session, order, False, False, 5)
        order.status = "CANCELLED"
        await session.commit()
        await sync_fill_page(client, session)
        for _ in range(2):
            await apply_confirmed_accounting(client, session)
            position = (await session.scalars(select(Position))).one()
            assert position.shares == 5 and position.entry_price == pytest.approx(0.52)
            assert position.entry_price_source == "confirmed_fills"
            assert position.entry_fee_basis == pytest.approx(0.05)
            assert order.status == "CANCELLED" and order.confirmed_size == 5
            assert order.average_fill_price == pytest.approx(0.52)

    database_case(case)


def test_external_fills_do_not_create_managed_positions():
    async def case(session, factory):
        client = client_for({"trades": [trade()], "next_cursor": "LTE="})
        await sync_fill_page(client, session)
        await apply_confirmed_accounting(client, session)
        assert (await session.scalars(select(Position))).all() == []

    database_case(case)


def test_historical_terminal_order_does_not_reopen_a_closed_position():
    async def case(session, factory):
        client = client_for({"trades": [trade()], "next_cursor": "LTE="})
        order = pending(purpose="open", status="FILLED", filled_size=0)
        position = Position(
            token_id="token-1",
            team="Old",
            question="Old",
            shares=0,
            entry_price=0.4,
            status="CLOSED_MANUAL",
            closed_at=datetime.now(UTC),
        )
        session.add_all([order, position])
        await session.commit()
        await sync_fill_page(client, session)
        await apply_confirmed_accounting(client, session)
        assert position.status == "CLOSED_MANUAL" and position.shares == 0
        assert order.confirmed_size == 2

    database_case(case)


def test_execution_report_actual_averages_cash_reference_slippage_and_pagination():
    async def case(session, factory):
        client = client_for(
            {
                "trades": [
                    trade(),
                    changed(id="t2", size="3", price=".6", match_time="1700000001", fee=".03"),
                    changed(
                        id="t3",
                        taker_order_id="sell",
                        side="SELL",
                        size="5",
                        price=".7",
                        match_time="1700000002",
                        fee=".05",
                    ),
                ],
                "next_cursor": "LTE=",
            }
        )
        session.add(pending(price=0.6))
        await session.commit()
        await sync_fill_page(client, session)
        report = await execution_report(client, session, limit=1)
        assert report["total_orders"] == 2 and report["total_fills"] == 3
        assert report["orders"][0]["side"] == "sell"
        assert report["orders"][0]["net_cash"] == pytest.approx(3.45)
        buy = (await execution_report(client, session, limit=1, offset=1))["orders"][0]
        assert buy["average_price"] == pytest.approx(0.52) and buy["fill_count"] == 2
        assert buy["net_cash"] == pytest.approx(-2.65)
        assert buy["slippage_pct"] == pytest.approx((0.52 - 0.6) / 0.6)
        history = await closed_execution_rows(client, session)
        assert len(history) == 1 and history[0]["gross_pnl"] == pytest.approx(0.9)
        assert history[0]["pnl"] == pytest.approx(0.8)

    database_case(case)


def test_unknown_fees_or_incomplete_history_never_report_net_profit():
    async def case(session, factory):
        client = client_for(
            {
                "trades": [changed(fee=None), changed(id="t2", side="SELL", match_time="1700000001")],
                "next_cursor": "LTE=",
            }
        )
        await sync_fill_page(client, session)
        row = (await closed_execution_rows(client, session))[0]
        assert row["pnl"] is None and row["fees"] is None and row["gross_pnl"] == 0
        state = await session.get(FillSyncState, account_key(client))
        state.skipped_count = 1
        await session.commit()
        assert (await closed_execution_rows(client, session))[0]["gross_pnl"] is None

    database_case(case)


def test_resolution_requires_an_explicit_winner_and_is_not_a_sell_fill():
    from app.db.models import ExecutionMarketMetadata

    async def case(session, factory):
        client = client_for({"trades": [trade()], "next_cursor": "LTE="})
        await sync_fill_page(client, session)
        detail = ExecutionMarketMetadata(
            cache_key="cache",
            account_key=account_key(client),
            condition_id="market-1",
            checked_at=datetime.now(UTC),
            data_json={"closed": True, "tokens": [{"token_id": "token-1", "winner": False}]},
        )
        session.add(detail)
        await session.commit()
        assert await closed_execution_rows(client, session) == []
        detail.data_json = {"closed": True, "tokens": [{"token_id": "token-1", "winner": True}]}
        await session.commit()
        row = (await closed_execution_rows(client, session))[0]
        assert row["settlement_value"] == 2 and row["pnl"] == pytest.approx(1.18)
        report = await execution_report(client, session)
        assert report["total_orders"] == 1 and report["orders"][0]["side"] == "buy"

    database_case(case)


def test_active_order_confirmed_delta_is_applied_once():
    async def case(session, factory):
        client = client_for({"trades": [trade()], "next_cursor": "LTE="})
        order = pending(purpose="open", size=5)
        session.add(order)
        await session.commit()
        await sync_fill_page(client, session)
        for _ in range(2):
            await apply_confirmed_accounting(client, session)
        position = (await session.scalars(select(Position))).one()
        assert position.shares == 2 and order.filled_size == 2 and order.status == "OPEN"

    database_case(case)


def test_entry_topup_keeps_prior_shares_and_resets_provisional_price_source():
    from app.services.managed_positions import Position as Candidate
    from app.services.managed_positions import _upsert_position

    async def case(session, factory):
        row = Position(
            token_id="token-1",
            team="One",
            question="Question",
            entry_price=0.3,
            shares=2,
            status="OPEN",
            entry_price_source="confirmed_fills",
            entry_fee_basis=0.01,
        )
        session.add(row)
        await session.commit()
        await _upsert_position(session, Candidate("One", "Question", "token-1", 0.6, 4))
        assert row.shares == 6 and row.entry_price == pytest.approx(0.5)
        assert row.entry_price_source == "estimate" and row.entry_fee_basis is None

    database_case(case)


def test_zero_cost_snapshot_does_not_divide_by_zero():
    from app.monitor.loop import _position_snapshot

    row = Position(
        token_id="token",
        strategy="managed_manual",
        team="One",
        question="Question",
        entry_price=0,
        shares=2,
        status="OPEN",
        entry_price_source="confirmed_fills",
    )
    snapshot = _position_snapshot(row, 0.5, "Open")
    assert snapshot["pnl"] == 1 and snapshot["pnl_pct"] is None
    assert snapshot["pnl_basis"] == "gross_before_fees"


def test_execution_routes_are_account_scoped_and_sync_only_wakes_worker(monkeypatch):
    import httpx
    from fastapi import FastAPI

    from app import safety
    from app.api.executions import router
    from app.deps import get_db_session, get_trading_desk_client

    monkeypatch.setattr(safety, "get_settings", lambda: SimpleNamespace(live_trading="0"))

    async def case(session, factory):
        client = client_for({"trades": [trade()], "next_cursor": "LTE="})
        await sync_fill_page(client, session)
        app = FastAPI()
        app.include_router(router)
        worker = SimpleNamespace(request_sync=lambda: setattr(worker, "woken", True), woken=False)
        app.state.fill_sync_manager = worker

        async def db():
            yield session

        app.dependency_overrides[get_db_session] = db
        app.dependency_overrides[get_trading_desk_client] = lambda: client
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as browser:
            response = await browser.get("/api/executions")
            assert response.status_code == 200 and response.json()["total_fills"] == 1
            response = await browser.get("/api/executions/order-1/fills")
            assert response.status_code == 200 and len(response.json()) == 1
            assert (await browser.get("/api/executions?limit=101")).status_code == 422
            assert (await browser.post("/api/executions/sync")).status_code == 200 and worker.woken
            app.dependency_overrides[get_trading_desk_client] = lambda: client_for(email="elsewhere@example.com")
            assert (await browser.get("/api/executions/order-1/fills")).json() == []
        client.place_market_order.assert_not_called()
        client.cancel_order.assert_not_called()

    database_case(case)


@pytest.mark.parametrize("quote", ["NaN", "bad", 0, 2, None])
def test_malformed_saved_quote_does_not_hide_confirmed_execution(quote):
    async def case(session, factory):
        client = client_for({"trades": [trade()], "next_cursor": "LTE="})
        row = OrderSubmission(
            request_id="saved-reference",
            operation="open",
            fingerprint="x",
            request_json={},
            status="COMPLETED",
            exchange_order_id="order-1",
            exchange_requests_json=[
                dict(method="POST", path="/v1/orders/market", body={"side": "buy"}, quote={"price": quote})
            ],
        )
        session.add(row)
        await session.commit()
        await sync_fill_page(client, session)
        result = (await execution_report(client, session))["orders"][0]
        assert result["average_price"] == 0.4 and result["reference_price"] is None
        assert result["slippage_pct"] is None

    database_case(case)


@pytest.mark.parametrize("value", ["", "NaN", "unknown"])
def test_invalid_fee_does_not_discard_valid_fill(value):
    rows, skipped, _ = normalize_page([changed(fee=value)], "account", set(), [])
    assert len(rows) == 1 and skipped == 0 and rows[0]["fee"] is None


def test_recovery_does_not_read_balances_for_unrelated_external_acquisitions():
    from app.services.managed_positions import recover_positions

    async def case(session, factory):
        client = client_for({"trades": [trade()], "next_cursor": "LTE="})
        client.balance_sync = AsyncMock()
        client.balance = AsyncMock()
        await sync_fill_page(client, session)
        # Even a prior managed order in this token cannot authorize a later external acquisition.
        session.add(pending(clob_order_id="different-old-order", purpose="open", status="FILLED"))
        await session.commit()
        assert await recover_positions(client, session) == []
        client.balance.assert_not_called()
        client.balance_sync.assert_not_called()

    database_case(case)


def test_closed_position_exit_price_uses_its_own_cycle_after_a_later_unmanaged_buy():
    async def case(session, factory):
        buy = trade()
        sell = changed(id="t2", taker_order_id="sell-1", side="SELL", size="2", price=".7", match_time="1700000100")
        external = changed(id="t3", taker_order_id="external", size="1", price=".5", match_time="1700001000")
        client = client_for({"trades": [buy, sell, external], "next_cursor": "LTE="})
        position = Position(
            token_id="token-1",
            team="Team",
            question="Question",
            shares=2,
            entry_price=0.4,
            status="CLOSED_STOP",
            closed_at=datetime.fromtimestamp(1700000130, UTC),
            exit_price=0.65,
            exit_price_source="estimate",
        )
        session.add_all([pending(purpose="open", status="FILLED", filled_size=2), position])
        await session.commit()
        await sync_fill_page(client, session)
        await apply_confirmed_accounting(client, session)
        assert position.exit_price == pytest.approx(0.7)
        assert position.exit_price_source == "confirmed_fills"

    database_case(case)
