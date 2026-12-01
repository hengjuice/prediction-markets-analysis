import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.quotes import router
from app.clients.trading_desk_client import TradingDeskError
from app.deps import get_trading_desk_client
from app.services.quotes import get_market_prices, get_quote


def client():
    return SimpleNamespace(
        orderbook=AsyncMock(
            return_value={
                "bids": [{"price": "0.4"}, {"price": "0.42"}, {"price": "0.41"}],
                "asks": [{"price": "0.48"}, {"price": "0.45"}, {"price": "0.46"}],
            }
        ),
        last_trade_price=AsyncMock(return_value={"price": "0.44"}),
        price_estimate=AsyncMock(return_value={"price": "0.46"}),
    )


def test_prices_return_top_of_book_without_fill_estimate_or_size():
    c = client()
    prices = asyncio.run(get_market_prices(c, "token"))
    assert prices["best_bid"] == 0.42 and prices["best_ask"] == 0.45
    assert prices["last_price"] == 0.44
    assert prices["spread"] == pytest.approx(0.03)
    assert prices["warnings"] == [] and prices["fetched_at"].endswith("+00:00")
    c.price_estimate.assert_not_awaited()


def test_partial_failure_keeps_last_trade_and_marks_book_unavailable():
    c = client()
    c.orderbook.side_effect = TradingDeskError(502, "upstream")
    prices = asyncio.run(get_market_prices(c, "token"))
    assert prices["last_price"] == 0.44 and prices["best_bid"] is None
    assert "Order book unavailable" in prices["warnings"]


def test_invalid_prices_are_not_displayed_as_live_prices():
    c = client()
    c.orderbook.return_value = {
        "bids": [{"price": "NaN"}, {"price": -1}, {"price": "0.4"}],
        "asks": [{"price": "Infinity"}, {"price": 2}],
    }
    c.last_trade_price.return_value = {"price": "NaN"}
    prices = asyncio.run(get_market_prices(c, "token"))
    assert prices["best_bid"] == 0.4 and prices["best_ask"] is None
    assert prices["last_price"] is None and prices["spread"] is None


def test_full_outage_reports_error_instead_of_fresh_empty_prices():
    c = client()
    c.orderbook.side_effect = TradingDeskError(502, "upstream")
    c.last_trade_price.side_effect = TradingDeskError(502, "upstream")
    with pytest.raises(TradingDeskError):
        asyncio.run(get_market_prices(c, "token"))


def test_prices_route_accepts_no_trade_amount():
    c = client()
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_trading_desk_client] = lambda: c
    with TestClient(app) as browser:
        response = browser.get("/api/markets/token/prices")
    assert response.status_code == 200
    assert response.json()["best_ask"] == 0.45
    c.price_estimate.assert_not_awaited()


def test_market_quote_still_estimates_when_price_reads_fail():
    c = client()
    c.orderbook.side_effect = TradingDeskError(502, "upstream")
    c.last_trade_price.side_effect = TradingDeskError(502, "upstream")
    quote = asyncio.run(get_quote(c, "token", "buy", 5))
    assert quote["estimated_price"] == 0.46
    assert quote["best_ask"] is None
