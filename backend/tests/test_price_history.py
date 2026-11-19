import asyncio

import httpx
import pytest
from fastapi import FastAPI

from app.api.discovery import router
from app.services.polymarket_discovery import HISTORY_RANGES, PolymarketDiscovery, normalize_history


def test_history_is_ordered_deduplicated_and_invalid_samples_are_excluded():
    points, skipped = normalize_history(
        [
            {"t": 110, "p": 0.7},
            {"t": "100", "p": "0.4"},
            {"t": 110, "p": 0.8},
            {"t": 120, "p": "NaN"},
            {"t": 121, "p": 1.1},
            {"t": 90, "p": 0.3},
            {"t": 300, "p": 0.5},
            {"t": True, "p": 0.5},
            None,
        ],
        100,
        200,
    )
    assert points == [{"t": 100, "p": 0.4}, {"t": 110, "p": 0.8}]
    assert skipped == 6


@pytest.mark.parametrize("period", list(HISTORY_RANGES))
def test_each_range_uses_the_exact_public_clob_token_and_sampling(period, monkeypatch):
    monkeypatch.setattr("app.services.polymarket_discovery.time.time", lambda: 2000000000)

    async def run():
        requests = []

        def handle(request):
            requests.append(request)
            return httpx.Response(200, json={"history": [{"t": 1999999990, "p": 0.42}]})

        client = PolymarketDiscovery(httpx.MockTransport(handle))
        try:
            data = await client.price_history("123456", period)
            request = requests[0]
            assert request.url.host == "clob.polymarket.com" and request.url.path == "/prices-history"
            assert request.url.params["market"] == "123456"
            assert request.url.params["interval"] == period
            assert request.url.params["fidelity"] == str(HISTORY_RANGES[period][1])
            assert "authorization" not in request.headers and request.method == "GET"
            assert data["history"] == [{"t": 1999999990, "p": 0.42}]
            await client.price_history("123456", period)
            assert len(requests) == 1
        finally:
            await client.close()

    asyncio.run(run())


def test_empty_history_is_valid_and_never_fabricates_prices():
    async def run():
        client = PolymarketDiscovery(httpx.MockTransport(lambda _: httpx.Response(200, json={"history": []})))
        try:
            assert (await client.price_history("123"))["history"] == []
        finally:
            await client.close()

    asyncio.run(run())


@pytest.mark.parametrize("body", [{}, {"history": None}, {"history": "bad"}])
def test_malformed_history_is_a_visible_error(body):
    async def run():
        client = PolymarketDiscovery(httpx.MockTransport(lambda _: httpx.Response(200, json=body)))
        try:
            with pytest.raises(ValueError):
                await client.price_history("123")
        finally:
            await client.close()

    asyncio.run(run())


def test_route_validates_token_and_range_without_trading_dependencies():
    async def run():
        calls = []

        def handle(request):
            calls.append(request)
            return httpx.Response(200, json={"history": []})

        client = PolymarketDiscovery(httpx.MockTransport(handle))
        app = FastAPI()
        app.include_router(router)
        app.state.polymarket_discovery = client
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as browser:
                assert (await browser.get("/api/discovery/history/123?time_range=1w")).status_code == 200
                for url in [
                    "/api/discovery/history/not-a-token",
                    "/api/discovery/history/123?time_range=bad",
                    "/api/discovery/history/" + ("1" * 101),
                ]:
                    assert (await browser.get(url)).status_code == 422
                assert len(calls) == 1
        finally:
            await client.close()

    asyncio.run(run())
