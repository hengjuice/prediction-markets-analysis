import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app import safety
from app.api.pending_orders import edit_order_endpoint
from app.api.positions import open_position
from app.api.submissions import get_submission, list_submissions
from app.clients.trading_desk_client import TradingDeskClient
from app.db.models import OrderSubmission, PendingOrder, Position
from app.schemas.pending_order import EditPendingOrderRequest
from app.schemas.position import OpenPositionRequest
from app.services.submission_intents import execute_submission
from tests.test_trading_features import database_case, pending


@pytest.fixture(autouse=True)
def enabled(monkeypatch):
    monkeypatch.setattr(safety, "get_settings", lambda: SimpleNamespace(live_trading="1"))


async def client_for(handler):
    client = TradingDeskClient("http://exchange.test", token="fake-token")
    await client.aclose()
    client._client = httpx.AsyncClient(base_url="http://exchange.test", transport=httpx.MockTransport(handler))
    return client


def accepted(request):
    if request.method == "POST" and request.url.path in ("/v1/orders", "/v1/orders/market"):
        return httpx.Response(200, json={"clob_order_id": "exchange-1"})
    if "tick-size" in request.url.path or "clob-info" in request.url.path:
        return httpx.Response(200, json={"minimum_tick_size": "0.01"})
    return httpx.Response(200, json={})


def test_identity_and_exact_wire_terms_are_committed_before_exchange_write():
    async def case(session, factory):
        seen = []

        async def handler(request):
            if request.method == "POST":
                async with factory() as inspection:
                    row = await inspection.get(OrderSubmission, "request-before-wire")
                    assert row.status == "SUBMITTING"
                    assert row.exchange_requests_json[0]["body"] == json.loads(request.content)
                seen.append(json.loads(request.content))
            return accepted(request)

        client = await client_for(handler)
        try:

            async def send(guarded):
                await guarded.place_market_order("token", "buy", 5, client_order_id="old-generated-id")
                return {"pending": False}

            result = await execute_submission(session, client, "request-before-wire", "open", {"stake": 5}, send)
            assert result["submission_status"] == "COMPLETED"
            assert seen[0]["client_order_id"] == "tc-request-before-wire"
            assert seen[0]["amount"] == "5"
        finally:
            await client.aclose()

    database_case(case)


def test_completed_retry_after_new_session_returns_saved_result_without_write():
    async def case(session, factory):
        writes = []

        def handler(request):
            if request.method == "POST":
                writes.append(request)
            return accepted(request)

        client = await client_for(handler)
        calls = 0

        async def send(guarded):
            nonlocal calls
            calls += 1
            await guarded.place_market_order("token", "sell", 2)
            return {"pending": False, "size": 2}

        try:
            first = await execute_submission(session, client, "persistent-request", "open", {"shares": 2}, send)
            async with factory() as new_session:
                second = await execute_submission(
                    new_session, client, "persistent-request", "open", {"shares": 2}, send
                )
            assert first == second and calls == 1 and len(writes) == 1
        finally:
            await client.aclose()

    database_case(case)


def test_concurrent_duplicate_returns_checking_while_only_one_order_is_sent():
    async def case(session, factory):
        sent = asyncio.Event()
        release = asyncio.Event()
        writes = []

        async def handler(request):
            if request.method == "POST":
                writes.append(request)
                sent.set()
                await release.wait()
            return accepted(request)

        client = await client_for(handler)

        async def send(guarded):
            await guarded.place_market_order("token", "buy", 5)
            return {"pending": False}

        task = asyncio.create_task(execute_submission(session, client, "simultaneous-request", "open", {}, send))
        try:
            await asyncio.wait_for(sent.wait(), 2)
            async with factory() as second_session:
                duplicate = await execute_submission(second_session, client, "simultaneous-request", "open", {}, send)
                assert duplicate.status_code == 202
            release.set()
            await task
            assert len(writes) == 1
        finally:
            release.set()
            await asyncio.gather(task, return_exceptions=True)
            await client.aclose()

    database_case(case)


def test_changed_terms_with_same_identity_are_rejected():
    async def case(session, factory):
        client = await client_for(accepted)
        try:
            await execute_submission(
                session, client, "unchanged-request", "open", {"stake": 5}, AsyncMock(return_value={"pending": False})
            )
            callback = AsyncMock()
            with pytest.raises(HTTPException) as error:
                await execute_submission(session, client, "unchanged-request", "open", {"stake": 10}, callback)
            assert error.value.status_code == 409
            callback.assert_not_awaited()
        finally:
            await client.aclose()

    database_case(case)


@pytest.mark.parametrize("failure", ["timeout", 409, 500])
def test_ambiguous_exchange_response_is_persisted_and_never_resent(failure):
    async def case(session, factory):
        writes = []

        def handler(request):
            writes.append(request)
            if failure == "timeout":
                raise httpx.ReadTimeout("Response lost")
            return httpx.Response(failure, json={"error": "Uncertain"})

        client = await client_for(handler)

        async def send(guarded):
            await guarded.place_market_order("token", "buy", 5)
            return {"pending": False}

        try:
            first = await execute_submission(session, client, "uncertain-request", "open", {}, send)
            assert first.status_code == 202
            row = await session.get(OrderSubmission, "uncertain-request")
            assert row.status == "UNCERTAIN"
            async with factory() as new_session:
                second = await execute_submission(new_session, client, "uncertain-request", "open", {}, send)
                assert second.status_code == 202
            assert len(writes) == 1
        finally:
            await client.aclose()

    database_case(case)


def test_definitive_rejection_is_cached_and_not_replayed_to_exchange():
    async def case(session, factory):
        writes = []

        def handler(request):
            writes.append(request)
            return httpx.Response(422, json={"error": "Insufficient balance"})

        client = await client_for(handler)

        async def send(guarded):
            await guarded.place_market_order("token", "buy", 5)

        try:
            for _ in range(2):
                with pytest.raises(HTTPException) as error:
                    await execute_submission(session, client, "rejected-request", "open", {}, send)
                assert error.value.status_code == 422
            assert len(writes) == 1
            assert (await session.get(OrderSubmission, "rejected-request")).status == "REJECTED"
        finally:
            await client.aclose()

    database_case(case)


def test_invalid_limit_is_rejected_before_exchange_write():
    async def case(session, factory):
        writes = []

        def handler(request):
            if request.method == "POST":
                writes.append(request)
            return accepted(request)

        client = await client_for(handler)

        async def send(guarded):
            await guarded.place_limit_order("token", "buy", 0.415, 5)

        try:
            with pytest.raises(HTTPException) as error:
                await execute_submission(session, client, "invalid-price-request", "open", {}, send)
            assert error.value.status_code == 422 and writes == []
            row = await session.get(OrderSubmission, "invalid-price-request")
            assert row.exchange_requests_json == [] and row.status == "REJECTED"
        finally:
            await client.aclose()

    database_case(case)


def test_accepted_order_with_local_failure_remains_uncertain_and_lookup_is_read_only():
    async def case(session, factory):
        writes = []

        def handler(request):
            if request.method == "POST":
                writes.append(request)
            if request.url.path == "/v1/orders/exchange-1":
                return httpx.Response(200, json={"status": "LIVE"})
            return accepted(request)

        client = await client_for(handler)

        async def send(guarded):
            await guarded.place_market_order("token", "buy", 5)
            raise RuntimeError("Simulated local processing failure")

        try:
            result = await execute_submission(session, client, "local-failure-request", "open", {}, send)
            assert result.status_code == 202
            row = await session.get(OrderSubmission, "local-failure-request")
            assert row.status == "UNCERTAIN" and row.exchange_order_id == "exchange-1"
            status = await get_submission(row.request_id, session, client)
            assert status["exchange_status"] == "LIVE"
            assert len(writes) == 1
            assert (await list_submissions(session))[0]["request_id"] == row.request_id
        finally:
            await client.aclose()

    database_case(case)


def test_manual_limit_route_does_not_create_duplicate_local_order():
    async def case(session, factory):
        writes = []

        def handler(request):
            if request.method == "POST":
                writes.append(request)
            return accepted(request)

        client = await client_for(handler)
        body = OpenPositionRequest(
            request_id="manual-limit-request",
            condition_id="condition",
            token_id="token",
            question="Question",
            outcome="Yes",
            order_type="limit",
            shares=5,
            limit_price=0.4,
            confirm=True,
        )
        try:
            first = await open_position(body, session, client)
            second = await open_position(body, session, client)
            assert first == second
            assert len(writes) == 1
            assert len((await session.scalars(select(PendingOrder))).all()) == 1
        finally:
            await client.aclose()

    database_case(case)


def test_manual_sell_retry_does_not_reduce_position_twice():
    async def case(session, factory):
        p = Position(token_id="token", team="Team", question="Question", entry_price=0.3, shares=10, status="OPEN")
        session.add(p)
        await session.commit()
        writes = []

        def handler(request):
            if request.url.path == "/v1/balance":
                return httpx.Response(200, json={"balance": "10"})
            if request.method == "GET" and request.url.path == "/v1/orders":
                return httpx.Response(200, json=[])
            if "price-estimate" in request.url.path:
                return httpx.Response(200, json={"price": "0.4"})
            if request.url.path == "/v1/orders/market":
                writes.append(request)
            return accepted(request)

        client = await client_for(handler)
        body = OpenPositionRequest(
            request_id="manual-sell-request",
            side="sell",
            condition_id="condition",
            token_id="token",
            question="Question",
            outcome="Yes",
            order_type="market",
            shares=2,
            confirm=True,
        )
        try:
            await open_position(body, session, client)
            await open_position(body, session, client)
            assert p.shares == 8 and len(writes) == 1
        finally:
            await client.aclose()

    database_case(case)


def test_replacement_retry_does_not_cancel_or_place_twice():
    async def case(session, factory):
        order = pending(purpose="open")
        session.add(order)
        await session.commit()
        writes = []

        def handler(request):
            if request.method in ("POST", "DELETE"):
                writes.append(request)
            if request.method == "DELETE":
                return httpx.Response(200, json={"canceled": ["order-1"]})
            if request.url.path == "/v1/orders/order-1":
                return httpx.Response(200, json={"status": "CANCELLED", "size_matched": "0"})
            return accepted(request)

        client = await client_for(handler)
        body = EditPendingOrderRequest(request_id="replace-order-request", price=0.41, confirm=True)
        try:
            first = await edit_order_endpoint(order.id, body, session, client)
            second = await edit_order_endpoint(order.id, body, session, client)
            assert first == second
            assert [request.method for request in writes] == ["DELETE", "POST"]
            assert json.loads(writes[-1].content)["client_order_id"] == "tc-replace-order-request"
            assert len((await session.scalars(select(PendingOrder))).all()) == 2
        finally:
            await client.aclose()

    database_case(case)


def test_strategy_batch_has_distinct_child_ids_and_is_not_replayed():
    async def case(session, factory):
        ids = []

        def handler(request):
            if request.method == "POST":
                ids.append(json.loads(request.content)["client_order_id"])
            return accepted(request)

        client = await client_for(handler)

        async def send(guarded):
            await guarded.place_market_order("token-a", "buy", 5)
            await guarded.place_market_order("token-b", "buy", 5)
            return {"entered": 2}

        try:
            for _ in range(2):
                await execute_submission(
                    session, client, "strategy-run-request", "strategy:scan", {}, send, allow_multiple=True
                )
            assert ids == ["tc-strategy-run-request", "tc-strategy-run-request-2"]
        finally:
            await client.aclose()

    database_case(case)


def test_swallowed_uncertain_child_does_not_mark_strategy_complete():
    async def case(session, factory):
        calls = []

        def handler(request):
            calls.append(request)
            if len(calls) == 2:
                raise httpx.ReadTimeout("Response lost")
            return accepted(request)

        client = await client_for(handler)

        async def send(guarded):
            await guarded.place_market_order("token-a", "buy", 5)
            try:
                await guarded.place_market_order("token-b", "buy", 5)
            except httpx.HTTPError:
                pass
            return {"entered": 1}

        try:
            result = await execute_submission(
                session, client, "partial-strategy-request", "strategy:scan", {}, send, allow_multiple=True
            )
            assert result.status_code == 202
            assert (await session.get(OrderSubmission, "partial-strategy-request")).status == "UNCERTAIN"
            await execute_submission(
                session, client, "partial-strategy-request", "strategy:scan", {}, send, allow_multiple=True
            )
            assert len(calls) == 2
        finally:
            await client.aclose()

    database_case(case)


def test_automatic_exit_timeout_is_not_resent_on_later_cycles_or_restart(monkeypatch):
    from app.monitor import loop

    monkeypatch.setattr(loop, "_fetch_price_and_metadata", AsyncMock(return_value=(0.2, {})))
    monkeypatch.setattr(loop, "account_summary", AsyncMock(return_value={"balance": 100}))

    async def case(session, factory):
        p = Position(token_id="token", team="Team", question="Question", entry_price=0.5, shares=5, status="OPEN")
        session.add(p)
        await session.commit()
        writes = []

        def handler(request):
            if request.url.path == "/v1/orders/market":
                writes.append(request)
                raise httpx.ReadTimeout("Response lost")
            if request.url.path == "/v1/orders":
                return httpx.Response(200, json=[])
            return accepted(request)

        client = await client_for(handler)
        broadcaster = SimpleNamespace(broadcast=AsyncMock())
        try:
            await loop.run_monitor_cycle(client, session, broadcaster)
            original = p.exit_request_id
            await loop.run_monitor_cycle(client, session, broadcaster)
            async with factory() as restarted:
                await loop.run_monitor_cycle(client, restarted, broadcaster)
                restored = await restarted.get(Position, p.id)
                assert restored.exit_request_id == original
            assert p.status == "OPEN" and len(writes) == 1
            assert (await session.get(OrderSubmission, original)).status == "UNCERTAIN"
            assert broadcaster.broadcast.call_args.args[0]["positions"][0]["status"] == "Exit status needs verification"
        finally:
            await client.aclose()

    database_case(case)


def test_automatic_exit_retries_only_after_definitive_rejection(monkeypatch):
    from app.monitor import loop

    monkeypatch.setattr(loop, "_fetch_price_and_metadata", AsyncMock(return_value=(0.2, {})))
    monkeypatch.setattr(loop, "account_summary", AsyncMock(return_value={"balance": 100}))

    async def case(session, factory):
        p = Position(token_id="token", team="Team", question="Question", entry_price=0.5, shares=5, status="OPEN")
        session.add(p)
        await session.commit()
        ids = []

        def handler(request):
            if request.url.path == "/v1/orders/market":
                ids.append(json.loads(request.content)["client_order_id"])
                if len(ids) == 1:
                    return httpx.Response(422, json={"error": "No liquidity"})
            if request.url.path == "/v1/orders":
                return httpx.Response(200, json=[])
            return accepted(request)

        client = await client_for(handler)
        try:
            broadcaster = SimpleNamespace(broadcast=AsyncMock())
            await loop.run_monitor_cycle(client, session, broadcaster)
            first_id = p.exit_request_id
            assert (await session.get(OrderSubmission, first_id)).status == "REJECTED"
            await loop.run_monitor_cycle(client, session, broadcaster)
            assert len(ids) == 2 and ids[0] != ids[1]
            assert p.status == "CLOSED_STOP"
        finally:
            await client.aclose()

    database_case(case)
