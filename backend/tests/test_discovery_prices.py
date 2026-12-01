import asyncio
import json
import time
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.discovery import router
from app.api.ws import router as socket_router
from app.services import discovery_prices as stream
from app.services.polymarket_discovery import PolymarketDiscovery


@pytest.mark.parametrize(
    "bid,ask,last,expected,basis",
    [
        (0.4, 0.5, 0.2, 0.45, "midpoint"),
        (0.2, 0.8, 0.6, 0.6, "last_trade"),
        (None, 0.5, 0.3, 0.3, "last_trade"),
        (0.4, None, None, None, "awaiting_last_trade"),
        (0.6, 0.5, 0.4, None, "unavailable"),
        (0, 0, 0.2, 0, "midpoint"),
        (None, None, None, None, "unavailable"),
        (0.3, 0.9, 0, 0, "last_trade"),
    ],
)
def test_browse_mark_matches_midpoint_or_last_trade_without_inventing_prices(bid, ask, last, expected, basis):
    result = stream.browse_quote(dict(best_bid=bid, best_ask=ask, last_price=last))
    assert result["price"] == expected and result["price_basis"] == basis


def test_book_ignores_invalid_and_zero_size_levels():
    result = stream.book_quote(
        {
            "asset_id": "111",
            "bids": [{"price": ".9", "size": 0}, {"price": ".4", "size": 4}, {"price": "NaN", "size": 5}],
            "asks": [{"price": ".45", "size": 0}, {"price": ".5", "size": 2}, {"price": ".51", "size": "NaN"}],
        },
        datetime.now(UTC).isoformat(),
    )
    assert result["price"] == 0.45 and result["token_id"] == "111" and result["source"] == "rest"


@pytest.mark.parametrize("values", [[], ["not-a-token"], ["1"] * 201, [True], {}, ["1" * 101]])
def test_subscription_is_bounded_and_token_ids_are_validated(values):
    with pytest.raises(ValueError):
        stream.tokens_from(values)


def test_batch_books_are_public_uncached_reads_and_match_by_exact_token():
    async def run():
        calls = []

        def handle(request):
            calls.append(request)
            assert (
                request.method == "POST" and request.url.host == "clob.polymarket.com" and request.url.path == "/books"
            )
            assert "authorization" not in request.headers
            assert json.loads(request.content) == [{"token_id": "111"}, {"token_id": "222"}]
            return httpx.Response(
                200,
                json=[
                    {"asset_id": "other", "bids": [{"price": ".8", "size": 5}], "asks": []},
                    {"asset_id": "111", "bids": [{"price": ".4", "size": 5}], "asks": [{"price": ".5", "size": 5}]},
                ],
            )

        client = PolymarketDiscovery(httpx.MockTransport(handle))
        try:
            first = await client.prices(["222", "111", "111"])
            await client.prices(["111", "222"])
            assert len(calls) == 2 and first["missing_tokens"] == ["222"]
            quotes = {q["token_id"]: q for q in first["prices"]}
            assert quotes["111"]["price"] == 0.45 and quotes["222"]["price"] is None
        finally:
            await client.close()

    asyncio.run(run())


def test_price_endpoint_is_independent_of_account_and_rejects_invalid_requests():
    app = FastAPI()
    app.include_router(router)
    app.state.polymarket_discovery = SimpleNamespace(
        prices=AsyncMock(return_value={"prices": [], "missing_tokens": []})
    )
    with TestClient(app) as browser:
        assert browser.post("/api/discovery/prices", json={"token_ids": ["111"]}).status_code == 200
        for tokens in ([], ["bad"], ["1"] * 201):
            assert browser.post("/api/discovery/prices", json={"token_ids": tokens}).status_code == 422
    app.state.polymarket_discovery.prices.assert_awaited_once_with(["111"])


def test_multiplexed_stream_filters_wrong_outcome_and_batches_multiple_changes(monkeypatch):
    async def run():
        stamp = str(int(time.time() * 1000))
        frames = [
            json.dumps(
                {
                    "event_type": "price_change",
                    "timestamp": stamp,
                    "price_changes": [
                        {"asset_id": "111", "best_bid": ".4", "best_ask": ".5"},
                        {"asset_id": "222", "best_bid": ".5", "best_ask": ".6"},
                        {"asset_id": "333", "best_bid": ".1", "best_ask": ".2"},
                    ],
                }
            )
        ]

        async def recv():
            if frames:
                return frames.pop(0)
            await asyncio.Event().wait()

        ws = SimpleNamespace(send=AsyncMock(), recv=recv)

        class Connection:
            async def __aenter__(self):
                return ws

            async def __aexit__(self, *args):
                pass

        monkeypatch.setattr(stream, "connect", lambda *args, **kwargs: Connection())
        generator = stream.public_quotes(["222", "111"])
        try:
            batch = await asyncio.wait_for(anext(generator), 1)
            assert {q["token_id"] for q in batch} == {"111", "222"}
            assert {round(q["price"], 2) for q in batch} == {0.45, 0.55}
            subscribe = json.loads(ws.send.call_args.args[0])
            assert subscribe["assets_ids"] == ["111", "222"] and "auth" not in subscribe
        finally:
            await generator.aclose()

    asyncio.run(run())


def test_discovery_socket_streams_public_quotes_and_validates_initial_tokens(monkeypatch):
    from starlette.websockets import WebSocketDisconnect

    async def quotes(tokens):
        assert tokens == ["111"]
        yield [{"token_id": "111", "price": 0.5}]
        await asyncio.Event().wait()

    monkeypatch.setattr(stream, "public_quotes", quotes)
    app = FastAPI()
    app.include_router(socket_router)
    with TestClient(app) as browser:
        with browser.websocket_connect("/ws/discovery") as ws:
            ws.send_json({"token_ids": ["111"]})
            assert ws.receive_json()["prices"][0]["price"] == 0.5
        with pytest.raises(WebSocketDisconnect):
            with browser.websocket_connect("/ws/discovery") as ws:
                ws.send_json({"token_ids": ["bad"]})
                ws.receive_json()
