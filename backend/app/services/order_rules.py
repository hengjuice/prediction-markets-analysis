"""Read exchange rules and validate before any limit order is submitted."""

from decimal import Decimal, InvalidOperation

from fastapi import HTTPException


def decimal_value(value) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("invalid number") from None
    if not result.is_finite():
        raise ValueError("number must be finite")
    return result


def _first(data: dict, *keys):
    return next((data[key] for key in keys if data.get(key) is not None), None)


async def get_order_rules(client, token_id: str, condition_id: str | None = None) -> dict:
    # Do not guess a tick when metadata is unavailable: no order should be
    # placed (or cancelled for replacement) without validated trading rules.
    from app.clients.trading_desk_client import TradingDeskError

    info = {}
    if condition_id:
        try:
            info = await client.clob_info(condition_id)
        except TradingDeskError:
            info = {}
    if not isinstance(info, dict):
        info = {}
    tick = _first(info, "minimum_tick_size", "tick_size", "min_tick_size")
    minimum = _first(info, "minimum_order_size", "min_order_size")
    if tick is None:
        response = await client.tick_size(token_id)
        tick = (
            _first(response, "minimum_tick_size", "tick_size", "min_tick_size")
            if isinstance(response, dict)
            else response
        )
    try:
        tick = decimal_value(tick)
        minimum = decimal_value(minimum) if minimum is not None else None
        if not 0 < tick < 1 or (minimum is not None and minimum <= 0):
            raise ValueError("invalid trading rules")
    except ValueError:
        raise TradingDeskError(502, "Exchange returned invalid limit-order rules") from None
    return {"tick_size": str(tick), "min_order_size": str(minimum) if minimum is not None else None}


def validate_limit_order(price, size, rules: dict) -> None:
    try:
        price, size = decimal_value(price), decimal_value(size)
        tick = decimal_value(rules["tick_size"])
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    if not 0 < price < 1 or price % tick != 0 or price % Decimal("0.0001") != 0:
        raise HTTPException(
            422, f"Limit price must be between 0 and 1, a multiple of {tick}, and at most 4 decimal places"
        )
    if size <= 0 or size % Decimal("0.000001") != 0:
        raise HTTPException(422, "Order size must be positive with at most 6 decimal places")
    minimum = rules.get("min_order_size")
    if minimum is not None and size < decimal_value(minimum):
        raise HTTPException(422, f"Minimum order size is {minimum} shares")


async def validate_order(client, token_id, condition_id, price, size) -> dict:
    rules = await get_order_rules(client, token_id, condition_id)
    validate_limit_order(price, size, rules)
    return rules
