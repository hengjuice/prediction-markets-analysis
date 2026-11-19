import asyncio

import httpx
import pytest
from fastapi import FastAPI

from app.api.discovery import router
from app.services.polymarket_discovery import PolymarketDiscovery, normalize_event, normalize_market


def market(**changes):
    return dict(
        id="10",
        conditionId="condition-A",
        question="Will A win?",
        groupItemTitle="A",
        outcomes='["Yes","No"]',
        clobTokenIds='["111","222"]',
        outcomePrices='["0.7","0.3"]',
        active=True,
        closed=False,
        acceptingOrders=True,
        enableOrderBook=True,
        **changes,
    )


def event():
    return dict(
        id="1",
        title="Election",
        slug="election",
        active=True,
        closed=False,
        markets=[market()],
        tags=[{"slug": "politics", "label": "Politics"}],
    )


def test_event_grouping_preserves_both_exact_tokens_conditions_and_prices():
    raw = event()
    raw["markets"].append(
        {
            **market(),
            "id": "11",
            "conditionId": "condition-B",
            "clobTokenIds": ["333", "444"],
            "outcomes": ["Yes", "No"],
            "outcomePrices": [".2", ".8"],
            "groupItemTitle": "B",
        }
    )
    result = normalize_event(raw)
    assert len(result["markets"]) == 2
    assert result["markets"][1]["outcomes"][1]["token_id"] == "444"
    assert result["markets"][1]["outcomes"][1]["price"] == 0.8
    assert result["markets"][1]["outcomes"][1]["condition_id"] == "condition-B"
    assert all(m["tradable"] for m in result["markets"])


@pytest.mark.parametrize(
    "changes",
    [
        {"version": "v2", "positionIds": ["111", "222"], "clobTokenIds": None},
        {"acceptingOrders": False},
        {"enableOrderBook": False},
        {"clobTokenIds": '["111"]'},
        {"clobTokenIds": '["bad","222"]'},
        {"conditionId": ""},
    ],
)
def test_unsupported_or_nontrading_markets_are_view_only(changes):
    result = normalize_market({**market(), **changes})
    assert not result["tradable"] and result["trade_warning"]


def test_missing_prices_do_not_get_attached_to_the_wrong_outcome():
    result = normalize_market({**market(), "outcomePrices": '[".7"]'})
    assert all(o["price"] is None for o in result["outcomes"])
    result = normalize_market({**market(), "outcomePrices": '["NaN",".3"]'})
    assert result["outcomes"][0]["price"] is None and result["outcomes"][1]["price"] == 0.3


def test_closed_markets_and_invalid_images_are_excluded():
    raw = event()
    raw["image"] = "javascript:bad"
    raw["markets"].append({**market(), "closed": True})
    result = normalize_event(raw)
    assert result["image"] is None and len(result["markets"]) == 1
    assert normalize_event({**event(), "closed": True}) is None
    assert normalize_event({**event(), "markets": None}) is None


def test_browse_uses_public_origin_real_tag_filters_and_offset_pagination():
    async def run():
        requests = []

        def handle(request):
            requests.append(request)
            assert request.url.host == "gamma-api.polymarket.com"
            assert "authorization" not in request.headers
            assert request.method == "GET"
            return httpx.Response(200, json=[event(), {**event(), "id": "2"}, {**event(), "id": "3"}])

        client = PolymarketDiscovery(httpx.MockTransport(handle))
        try:
            data = await client.events(category="politics", page=2, limit=2)
            assert data["has_more"] and len(data["events"]) == 2
            params = requests[0].url.params
            assert params["tag_slug"] == "politics" and params["offset"] == "2" and params["limit"] == "3"
            assert params["order"] == "volume24hr" and params["closed"] == "false"
            await client.events(category="politics", page=2, limit=2)
            assert len(requests) == 1
        finally:
            await client.close()

    asyncio.run(run())


def test_search_uses_polymarket_search_pagination_and_relevance():
    async def run():
        requests = []

        def handle(request):
            requests.append(request)
            return httpx.Response(200, json={"events": [event()], "pagination": {"hasMore": True}})

        client = PolymarketDiscovery(httpx.MockTransport(handle))
        try:
            data = await client.events("election", "politics", page=3, limit=12)
            assert data["has_more"] and data["sort"] == "relevance"
            assert requests[0].url.path == "/public-search"
            assert requests[0].url.params["page"] == "3" and requests[0].url.params["events_tag"] == "politics"
            assert requests[0].url.params["search_profiles"] == "false"
        finally:
            await client.close()

    asyncio.run(run())


def test_api_needs_no_trading_desk_dependency_and_validates_queries():
    async def run():
        calls = []

        def handle(request):
            calls.append(request)
            return httpx.Response(200, json=event() if request.url.path == "/events/1" else [event()])

        public = PolymarketDiscovery(httpx.MockTransport(handle))
        app = FastAPI()
        app.include_router(router)
        app.state.polymarket_discovery = public
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                assert (await client.get("/api/discovery/events")).json()["source"] == "Polymarket Gamma"
                assert (await client.get("/api/discovery/events/1")).json()["id"] == "1"
                for query in ["page=0", "limit=1000", "category=not-real", "sort=unknown"]:
                    assert (await client.get("/api/discovery/events?" + query)).status_code == 422
                assert (await client.get("/api/discovery/events/evil")).status_code == 422
            assert len(calls) == 2
        finally:
            await public.close()

    asyncio.run(run())


def test_upstream_failure_is_visible_and_does_not_fall_back_to_trading_desk(monkeypatch):
    async def run():
        async def no_wait(*args):
            pass

        monkeypatch.setattr("app.services.polymarket_discovery.asyncio.sleep", no_wait)
        calls = []

        def handle(request):
            calls.append(request)
            return httpx.Response(503, json={})

        public = PolymarketDiscovery(httpx.MockTransport(handle))
        app = FastAPI()
        app.include_router(router)
        app.state.polymarket_discovery = public
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                response = await client.get("/api/discovery/events")
                assert response.status_code == 502
                assert len(calls) == 3 and all(r.url.host == "gamma-api.polymarket.com" for r in calls)
        finally:
            await public.close()

    asyncio.run(run())
