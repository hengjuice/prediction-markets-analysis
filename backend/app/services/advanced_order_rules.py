import asyncio
import math
import time

from fastapi import HTTPException


def validate_duration(time_in_force="GTC", expiration=None, *, check_future=True):
    if time_in_force not in {"GTC", "GTD"}:
        raise HTTPException(422, "Limit orders support GTC or GTD")
    if time_in_force == "GTD" and (
        not isinstance(expiration, int)
        or isinstance(expiration, bool)
        or check_future
        and expiration <= time.time() + 60
    ):
        raise HTTPException(422, "Expiry must be more than 60 seconds in the future")
    if time_in_force == "GTC" and expiration is not None:
        raise HTTPException(422, "An expiry is only valid for GTD orders")


async def trailing_bid(client, token):
    """Only a fresh, outcome-specific bid can advance or trigger a trail."""
    try:
        book = await asyncio.wait_for(client.orderbook(token), timeout=3)
        if not isinstance(book, dict) or (book.get("asset_id") is not None and str(book["asset_id"]) != token):
            return None
        if book.get("timestamp") is not None:
            stamp = float(book["timestamp"])
            if stamp > 1e11:
                stamp /= 1000
            if not math.isfinite(stamp) or abs(time.time() - stamp) > 15:
                return None
        bids = [float(r["price"]) for r in book.get("bids", []) if float(r.get("size", 0)) > 0]
        if not bids or any(not math.isfinite(p) or not 0 < p <= 1 for p in bids):
            return None
        return max(bids)
    except Exception:
        return None


def advance_trail(row, bid):
    fraction = row.trailing_stop
    if fraction is None or bid is None or not math.isfinite(bid) or not 0 < bid <= 1:
        return False
    peak = row.trailing_high_water
    # Activation starts from the first observed bid, never a quoted entry.
    row.trailing_high_water = max(peak, bid) if peak is not None else bid
    return peak is not None and bid <= row.trailing_high_water * (1 - fraction)


def fixed_exit_reason(row, current_price):
    if current_price is None or not math.isfinite(current_price) or row.entry_price <= 0:
        return None
    change = current_price / row.entry_price - 1
    if row.stop_loss_enabled and change <= -row.stop_loss:
        return "Stop-loss"
    if row.take_profit_enabled and change >= min(row.take_profit, 1 / row.entry_price - 1):
        return "Take-profit"
    return None
