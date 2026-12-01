"""Order sizing and owned-share sell execution for the manual order ticket."""

from datetime import UTC, datetime
from decimal import ROUND_DOWN, Decimal

from fastapi import HTTPException
from sqlalchemy import select

from app.clients.trading_desk_client import TradingDeskError
from app.db.models import PendingOrder, Position, RunLog
from app.safety import assert_live_enabled
from app.services import market_parsing
from app.services.managed_positions import conditional_shares
from app.services.order_lock import serialized_order_update
from app.services.order_reconciliation import order_list
from app.services.order_rules import decimal_value, validate_order


def dollar_shares(amount: float, price: float) -> float:
    amount, price = decimal_value(amount), decimal_value(price)
    if amount <= 0 or not 0 < price < 1:
        raise HTTPException(422, "A positive dollar amount and a price between 0 and 1 are required")
    shares = (amount / price).quantize(Decimal("0.000001"), rounding=ROUND_DOWN)
    if shares <= 0:
        raise HTTPException(422, "Dollar amount is too small for one share-size increment")
    return float(shares)


async def sell_holdings(client, token_id: str) -> dict:
    # The wallet balance can include shares committed to resting sell orders.
    # Consult the exchange, including orders not created by this application.
    total = decimal_value(await conditional_shares(client, token_id, refresh=True))
    reserved = Decimal(0)
    for order in order_list(await client.list_open_orders(asset_id=token_id)):
        if not isinstance(order, dict):
            raise TradingDeskError(502, "Cannot verify open-order reservations")
        asset = order.get("asset_id") or order.get("token_id")
        if not asset:
            raise TradingDeskError(502, "Cannot identify reserved sell shares")
        if str(asset) != token_id:
            continue
        if str(order.get("side", "")).lower() != "sell":
            continue
        try:
            original = decimal_value(order.get("original_size", order.get("size")))
            matched = decimal_value(order.get("size_matched", order.get("matched_size", 0)))
            if original < 0 or matched < 0:
                raise ValueError("Invalid reservation")
        except ValueError:
            raise TradingDeskError(502, "Cannot verify reserved sell shares") from None
        reserved += max(Decimal(0), original - matched)
    return {
        "total_shares": float(total),
        "reserved_shares": float(reserved),
        "available_shares": float(max(Decimal(0), total - reserved)),
    }


@serialized_order_update
async def submit_sell(client, session, body) -> dict:
    assert_live_enabled()
    size = body.shares
    reference = body.limit_price
    if body.stake is not None:
        if body.order_type == "market":
            book = await client.orderbook(body.token_id)
            bids = [decimal_value(row["price"]) for row in book.get("bids", [])]
            if not bids:
                raise HTTPException(422, "No bids available to estimate the sell dollar amount")
            reference = float(max(bids))
        size = dollar_shares(body.stake, reference)
    if size is None or size <= 0 or decimal_value(size) % Decimal("0.000001") != 0:
        raise HTTPException(422, "Sell size must be positive with at most six decimal places")
    holdings = await sell_holdings(client, body.token_id)
    if decimal_value(size) > decimal_value(holdings["available_shares"]):
        raise HTTPException(
            409, f"Only {holdings['available_shares']:.6f} shares are available after resting sell orders"
        )
    row = await session.scalar(select(Position).where(Position.token_id == body.token_id, Position.status == "OPEN"))
    if body.order_type == "limit":
        await validate_order(client, body.token_id, body.condition_id, body.limit_price, size)
        # Keep the monitor's one-exit-order invariant for managed positions.
        if row is not None:
            existing = await session.scalar(
                select(PendingOrder.id).where(
                    PendingOrder.position_id == row.id, PendingOrder.status == "OPEN", PendingOrder.purpose == "exit"
                )
            )
            if existing is not None:
                raise HTTPException(409, "This position already has a resting exit order; edit or cancel it first")
        result = await client.place_limit_order(
            body.token_id,
            "sell",
            body.limit_price,
            size,
            order_type=body.time_in_force,
            condition_id=body.condition_id,
            **({"expiration": body.expiration} if body.expiration is not None else {}),
        )
        order_id = result.get("clob_order_id")
        if not order_id:
            raise TradingDeskError(502, "Exchange did not return an order id; verify open orders before retrying")
        order = PendingOrder(
            clob_order_id=str(order_id),
            token_id=body.token_id,
            condition_id=body.condition_id,
            side="sell",
            price=body.limit_price,
            size=size,
            purpose="exit" if row is not None else "unmanaged",
            position_id=row.id if row else None,
            strategy=row.strategy if row else "unmanaged",
            question=body.question,
            outcome=body.outcome,
            status="OPEN",
            time_in_force=body.time_in_force,
            expiration=body.expiration,
        )
        session.add(order)
        await session.flush()
        response = {
            "pending": True,
            "id": order.id,
            "side": "sell",
            "size": size,
            "price": body.limit_price,
            "status": "OPEN",
        }
    else:
        estimate = await client.price_estimate(body.token_id, "sell", size, "FOK")
        exit_price = market_parsing.number(estimate, "price", "estimated_price", "execution_price")
        result = await client.place_market_order(
            body.token_id,
            "sell",
            size,
            order_type="FOK",
            client_order_id=f"manual-sell-{body.token_id}-{datetime.now(UTC).timestamp()}",
        )
        if row is not None:
            previous_shares = row.shares
            row.shares = max(0, row.shares - size)
            if row.entry_fee_basis is not None and previous_shares > 0:
                row.entry_fee_basis *= row.shares / previous_shares
            if row.shares <= 0.0000005:
                row.status = "CLOSED_MANUAL"
                row.closed_at = datetime.now(UTC)
                row.closed_reason = "Manual sell"
                row.exit_price = exit_price
                row.exit_price_source = "estimate"
        response = {"pending": False, "side": "sell", "size": size, "estimated_price": exit_price}
    session.add(
        RunLog(
            strategy_key=row.strategy if row else "manual_sell",
            action="sell",
            payload_json={
                "token_id": body.token_id,
                "order_type": body.order_type,
                "shares": size,
                "dollar_amount": body.stake,
            },
            result_json=result,
            live=True,
        )
    )
    await session.commit()
    return response
