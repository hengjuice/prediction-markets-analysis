"""Read-only, timestamped depth and fee estimates. No guessed zero fees."""

import asyncio
from datetime import UTC, datetime
from decimal import Decimal

from app.services.order_rules import decimal_value as dec


def walk_book(book, side, amount):
    """BUY amount is cash notional; SELL amount is shares, matching Trading Desk."""
    levels = []
    for row in book.get("asks" if side == "buy" else "bids", []):
        price, size = dec(row["price"]), dec(row["size"])
        if not 0 < price <= 1 or size < 0:
            raise ValueError("Invalid order book")
        levels.append((price, size))
    levels.sort(reverse=side == "sell")
    remaining = dec(amount)
    shares = notional = Decimal(0)
    consumed = []
    for price, available in levels:
        size = min(available, remaining / price if side == "buy" else remaining)
        if size <= 0:
            continue
        shares += size
        notional += size * price
        remaining -= size * price if side == "buy" else size
        consumed.append((price, size))
        if remaining <= Decimal("0.000000001"):
            break
    return shares, notional, remaining <= Decimal("0.000000001"), consumed


async def preview(client, token, side, amount):
    book_result, fee_result = await asyncio.gather(
        asyncio.wait_for(client.orderbook(token), timeout=8),
        asyncio.wait_for(client.fee_rate(token), timeout=8),
        return_exceptions=True,
    )
    warnings = []
    shares = notional = Decimal(0)
    levels = []
    complete = False
    best_bid = best_ask = None
    try:
        if isinstance(book_result, Exception):
            raise ValueError("Book unavailable")
        shares, notional, complete, levels = walk_book(book_result, side, amount)
        best_bid = max((dec(row["price"]) for row in book_result.get("bids", []) if dec(row["size"]) > 0), default=None)
        best_ask = min((dec(row["price"]) for row in book_result.get("asks", []) if dec(row["size"]) > 0), default=None)
    except (ValueError, TypeError, KeyError, ArithmeticError):
        warnings.append("Order book unavailable or malformed")
    fee = None
    rate = exponent = None
    try:
        if isinstance(fee_result, Exception):
            raise ValueError("Fee unavailable")
        rate = dec(fee_result["fee_rate"])
        exponent = dec(fee_result.get("fee_exponent", 1))
        if rate < 0 or not 0 <= exponent <= 10:
            raise ValueError("Invalid fee parameters")
        fee = (
            sum((size * rate * (price * (1 - price)) ** exponent for price, size in levels), Decimal(0))
            if complete
            else None
        )
    except (ValueError, TypeError, KeyError, ArithmeticError):
        rate = exponent = None
        warnings.append("Trading fee estimate unavailable")
    if not complete:
        warnings.append("Insufficient displayed liquidity for the requested amount")
    average = notional / shares if shares else None
    reference = best_ask if side == "buy" else best_bid
    slippage = (
        ((average - reference) if side == "buy" else (reference - average)) / reference
        if average is not None and reference
        else None
    )
    spread = best_ask - best_bid if best_ask is not None and best_bid is not None else None
    if spread is not None and spread > Decimal(".05"):
        warnings.append("Wide spread")
    return dict(
        token_id=token,
        side=side,
        amount=float(amount),
        fetched_at=datetime.now(UTC).isoformat(),
        complete=complete,
        shares=float(shares),
        notional=float(notional),
        condition_id=fee_result.get("condition_id") if isinstance(fee_result, dict) else None,
        fee_rate=float(rate) if rate is not None else None,
        fee_exponent=float(exponent) if exponent is not None else None,
        average_price=float(average) if average is not None else None,
        estimated_fee=float(fee) if fee is not None else None,
        total=float(notional + fee if side == "buy" else notional - fee) if fee is not None and complete else None,
        best_bid=float(best_bid) if best_bid is not None else None,
        best_ask=float(best_ask) if best_ask is not None else None,
        spread=float(spread) if spread is not None else None,
        slippage_pct=float(slippage) if slippage is not None else None,
        warnings=warnings,
    )
