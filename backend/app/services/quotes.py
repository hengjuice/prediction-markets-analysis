"""Pre-trade price quotes — the direct fix for "I didn't know about
slippage": shows best bid/ask and the actual FOK fill estimate for a given
side/amount *before* the user commits to an order, for both entering and
exiting a position.
"""

from __future__ import annotations

import asyncio
import math
from datetime import UTC, datetime

from app.clients.trading_desk_client import TradingDeskClient, TradingDeskError
from app.services import market_parsing


async def get_quote(client: TradingDeskClient, token_id: str, side: str, amount: float) -> dict:
    try:
        prices = await get_market_prices(client, token_id)
    except TradingDeskError:
        prices = {"best_bid": None, "best_ask": None, "last_price": None}
    best_bid = prices["best_bid"]
    best_ask = prices["best_ask"]
    last_price = prices["last_price"]

    estimated_price = None
    estimated_fill_error = None
    try:
        estimate = await client.price_estimate(token_id, side, amount, "FOK")
        estimated_price = market_parsing.number(estimate, "price", "estimated_price", "execution_price", default=None)
    except TradingDeskError as error:
        estimated_fill_error = str(error.body)

    reference = best_ask if side == "buy" else best_bid
    slippage_pct = None
    if estimated_price is not None and reference:
        slippage_pct = (
            (estimated_price - reference) / reference if side == "buy" else (reference - estimated_price) / reference
        )

    return {
        "token_id": token_id,
        "side": side,
        "amount": amount,
        "best_bid": best_bid,
        "best_ask": best_ask,
        "last_price": last_price,
        "estimated_price": estimated_price,
        "estimated_fill_error": estimated_fill_error,
        "slippage_pct": slippage_pct,
    }


def _valid_price(value):
    try:
        price = float(value)
    except (ValueError, TypeError):
        return None
    return price if math.isfinite(price) and 0 <= price <= 1 else None


async def get_market_prices(client: TradingDeskClient, token_id: str) -> dict:
    """Read-only top of book and last trade; no size or fill estimate needed."""
    book, last = await asyncio.gather(
        client.orderbook(token_id), client.last_trade_price(token_id), return_exceptions=True
    )
    warnings = []
    best_bid = best_ask = last_price = None
    book_valid = isinstance(book, dict)
    if book_valid:
        bids = [_valid_price(level.get("price")) for level in (book.get("bids") or []) if isinstance(level, dict)]
        asks = [_valid_price(level.get("price")) for level in (book.get("asks") or []) if isinstance(level, dict)]
        best_bid = max((p for p in bids if p is not None), default=None)
        best_ask = min((p for p in asks if p is not None), default=None)
    else:
        warnings.append("Order book unavailable")
    if isinstance(last, dict):
        for key in ("price", "last_trade_price", "last_price"):
            last_price = _valid_price(last.get(key))
            if last_price is not None:
                break
    if last_price is None:
        warnings.append("Last trade price unavailable")
    if not book_valid and last_price is None:
        raise TradingDeskError(502, "Live market prices are unavailable")
    return {
        "token_id": token_id,
        "best_bid": best_bid,
        "best_ask": best_ask,
        "last_price": last_price,
        "spread": best_ask - best_bid if best_ask is not None and best_bid is not None else None,
        "fetched_at": datetime.now(UTC).isoformat(),
        "warnings": warnings,
    }
