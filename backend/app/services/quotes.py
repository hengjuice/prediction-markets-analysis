"""Pre-trade price quotes — the direct fix for "I didn't know about
slippage": shows best bid/ask and the actual FOK fill estimate for a given
side/amount *before* the user commits to an order, for both entering and
exiting a position.
"""
from __future__ import annotations

from app.clients.trading_desk_client import TradingDeskClient, TradingDeskError
from app.services import market_parsing


async def get_quote(client: TradingDeskClient, token_id: str, side: str, amount: float) -> dict:
    best_bid = None
    best_ask = None
    try:
        book = await client.orderbook(token_id)
        bid_prices = [
            market_parsing.number(level, "price") for level in (book.get("bids") or [])
        ]
        ask_prices = [
            market_parsing.number(level, "price") for level in (book.get("asks") or [])
        ]
        # Levels aren't guaranteed sorted — best bid is the highest price a
        # buyer's offering, best ask is the lowest price a seller wants.
        best_bid = max(bid_prices) if bid_prices else None
        best_ask = min(ask_prices) if ask_prices else None
    except (TradingDeskError, ValueError):
        pass

    last_price = None
    try:
        quote = await client.last_trade_price(token_id)
        last_price = market_parsing.number(quote, "price", "last_trade_price", "last_price", default=None)
    except (TradingDeskError, ValueError):
        pass

    estimated_price = None
    estimated_fill_error = None
    try:
        estimate = await client.price_estimate(token_id, side, amount, "FOK")
        estimated_price = market_parsing.number(
            estimate, "price", "estimated_price", "execution_price", default=None
        )
    except TradingDeskError as error:
        estimated_fill_error = str(error.body)

    reference = best_ask if side == "buy" else best_bid
    slippage_pct = None
    if estimated_price is not None and reference:
        slippage_pct = (estimated_price - reference) / reference if side == "buy" else (reference - estimated_price) / reference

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
