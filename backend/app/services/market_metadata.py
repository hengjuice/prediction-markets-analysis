"""Extracts the extra display-only market fields the frontend's positions
table wants (image, volume, liquidity, bid/ask/spread, price-change stats,
timing) from a ``market_detail`` response.

These are read-only enrichment for the UI, not used in any trading logic —
kept separate from ``market_parsing.py`` (which feeds strategy decisions).
"""

from __future__ import annotations

from typing import Any

from app.clients.trading_desk_client import TradingDeskClient, TradingDeskError
from app.services import market_parsing


def _float_or_none(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def extract_metadata(market: dict[str, Any]) -> dict[str, Any]:
    return {
        "image": market.get("image"),
        "icon": market.get("icon"),
        "slug": market.get("slug"),
        "volume": _float_or_none(
            market.get("volumeNum") if market.get("volumeNum") is not None else market.get("volume")
        ),
        "liquidity": _float_or_none(
            market.get("liquidityNum") if market.get("liquidityNum") is not None else market.get("liquidity")
        ),
        "volume_24hr": _float_or_none(market.get("volume24hr")),
        "best_bid": _float_or_none(market.get("bestBid")),
        "best_ask": _float_or_none(market.get("bestAsk")),
        "spread": _float_or_none(market.get("spread")),
        "one_hour_price_change": _float_or_none(market.get("oneHourPriceChange")),
        "one_day_price_change": _float_or_none(market.get("oneDayPriceChange")),
        "one_week_price_change": _float_or_none(market.get("oneWeekPriceChange")),
        "one_month_price_change": _float_or_none(market.get("oneMonthPriceChange")),
        "one_year_price_change": _float_or_none(market.get("oneYearPriceChange")),
        "start_date": market.get("startDateIso") or market.get("startDate"),
        "end_date": market.get("endDateIso") or market.get("endDate"),
        "game_start_time": market.get("gameStartTime"),
    }


def find_price_and_metadata(
    markets: list[dict[str, Any]], token_id: str, condition_id: str
) -> tuple[float | None, dict[str, Any]]:
    """Find the market carrying ``token_id`` among ``markets`` (a keyword
    search result, which may include unrelated markets) and return its
    current price for that specific outcome plus its display metadata.
    """
    for market in markets:
        if condition_id and str(market.get("conditionId") or "") != condition_id:
            continue
        prices = market_parsing.token_prices(market)
        if token_id in prices:
            return prices[token_id], extract_metadata(market)

    # Fall back to a token-only match if the condition_id didn't line up
    # (e.g. legacy rows recovered before that column existed).
    for market in markets:
        prices = market_parsing.token_prices(market)
        if token_id in prices:
            return prices[token_id], extract_metadata(market)

    return None, {}


async def fetch_price_and_metadata(
    client: TradingDeskClient, question: str, token_id: str, condition_id: str
) -> tuple[float | None, dict[str, Any]]:
    """Get a token's current price plus the display-only market metadata (see
    ``extract_metadata``) in one ``list_markets`` call — that endpoint
    (unlike ``market_detail``) returns the full Polymarket-shaped market
    object. Falls back to the plain ``last_trade_price`` call (no metadata)
    if the keyword search can't find the market, e.g. an unusual question
    format or a keyword search miss.

    Shared by the position monitor loop and the pending-orders listing so
    both surfaces show the same enrichment (volume, liquidity, bid/ask,
    spread, price-change stats, timing) for a token, not just positions.
    """
    keyword = market_parsing.market_search_keyword(question)
    if keyword:
        try:
            response = await client.list_markets(active=True, keyword=keyword)
            markets = market_parsing.market_list(response)
            price, metadata = find_price_and_metadata(markets, token_id, condition_id)
            if price is not None:
                return price, metadata
        except TradingDeskError:
            pass

    quote = await client.last_trade_price(token_id)
    price = market_parsing.number(quote, "price", "last_trade_price", "last_price")
    return price, {}
