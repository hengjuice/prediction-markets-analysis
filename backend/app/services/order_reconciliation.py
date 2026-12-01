"""Discover exchange orders without enabling automatic position management."""

import logging

from fastapi import HTTPException
from sqlalchemy import select

from app.db.models import PendingOrder, Position, RunLog
from app.services.order_lock import serialized_order_update
from app.services.order_rules import decimal_value

logger = logging.getLogger(__name__)


def order_list(response) -> list:
    if isinstance(response, list):
        return response
    if isinstance(response, dict):
        for key in ("orders", "data"):
            if isinstance(response.get(key), list):
                return response[key]
    raise ValueError("Exchange open-order response has an unsupported format")


def normalized_order(raw: dict) -> dict:
    order_id = raw.get("id") or raw.get("clob_order_id") or raw.get("order_id")
    token = raw.get("asset_id") or raw.get("token_id")
    side = str(raw.get("side", "")).lower()
    price = decimal_value(raw.get("price"))
    size = decimal_value(raw.get("original_size", raw.get("size")))
    if not order_id or not token or side not in {"buy", "sell"} or not 0 < price < 1 or size <= 0:
        raise ValueError("Invalid exchange order")
    condition = raw.get("market") or raw.get("condition_id")
    expiry = raw.get("expiration")
    try:
        expiry = int(expiry) if expiry is not None else None
    except (ValueError, TypeError):
        raise ValueError("Invalid exchange expiry") from None
    expiry = expiry if expiry is not None and expiry > 0 else None
    duration = str(raw.get("order_type") or raw.get("time_in_force") or ("GTD" if expiry else "GTC")).upper()
    if duration not in {"GTC", "GTD"} or duration == "GTD" and expiry is None:
        raise ValueError("Unsupported exchange duration")
    return dict(
        clob_order_id=str(order_id),
        token_id=str(token),
        condition_id=str(condition) if condition else None,
        side=side,
        price=float(price),
        size=float(size),
        time_in_force=duration,
        expiration=expiry if duration == "GTD" else None,
        question=str(raw.get("question") or f"Token {str(token)[:16]}"),
        outcome=str(raw.get("outcome") or ""),
    )


@serialized_order_update
async def reconcile_open_orders(client, session) -> int:
    rows = order_list(await client.list_open_orders())
    return await store_open_orders(session, rows)


async def store_open_orders(session, rows: list) -> int:
    existing = {row.clob_order_id: row for row in (await session.scalars(select(PendingOrder))).all()}
    added = 0
    for raw in rows:
        if not isinstance(raw, dict):
            continue
        try:
            values = normalized_order(raw)
        except ValueError:
            logger.warning("Skipping malformed exchange open order")
            continue
        if values["clob_order_id"] in existing:
            continue
        row = PendingOrder(**values, purpose="unmanaged", strategy="unmanaged", status="OPEN")
        session.add(row)
        existing[row.clob_order_id] = row
        added += 1
    if added:
        session.add(
            RunLog(strategy_key="reconciliation", action="discover_orders", result_json={"added": added}, live=False)
        )
        await session.commit()
    # Absence from this list is not evidence of a fill or cancellation. The
    # per-order status checks remain authoritative for locally known orders.
    return added


@serialized_order_update
async def track_order(client, session, order: PendingOrder, stop_loss: float, take_profit: float):
    await session.refresh(order)
    if order.status != "OPEN" or order.purpose != "unmanaged" or order.side != "buy" or (order.filled_size or 0) > 0:
        raise HTTPException(409, "Only an open unmanaged buy order can be tracked")
    # Do not attach automatic exits to pre-existing or partially filled holdings.
    existing_position = await session.scalar(
        select(Position.id).where(Position.token_id == order.token_id, Position.status == "OPEN")
    )
    other_order = await session.scalar(
        select(PendingOrder.id).where(
            PendingOrder.token_id == order.token_id,
            PendingOrder.status == "OPEN",
            PendingOrder.purpose != "unmanaged",
            PendingOrder.id != order.id,
        )
    )
    if existing_position is not None or other_order is not None:
        raise HTTPException(409, "This token already has a managed position or entry order")
    response = await client.get_order(order.clob_order_id)
    if not isinstance(response, dict):
        raise HTTPException(409, "Cannot verify that this order is still open")
    status = str(response.get("status") or response.get("order_status") or "").upper()
    try:
        matched_value = next(
            (
                response[key]
                for key in ("size_matched", "matched_size", "filled_size", "matchedAmount")
                if response.get(key) is not None
            ),
            None,
        )
        matched = decimal_value(matched_value)
    except ValueError:
        raise HTTPException(409, "Cannot verify order fills") from None
    if status not in {"LIVE", "OPEN", "UNMATCHED"} or matched != 0:
        raise HTTPException(409, "Only a verified, completely unfilled order can be tracked")
    order.purpose = "open"
    order.strategy = "managed_manual"
    order.stop_loss = stop_loss
    order.take_profit = take_profit
    session.add(
        RunLog(
            strategy_key="managed_manual",
            action="track_order",
            payload_json={"order_id": order.id, "stop_loss": stop_loss, "take_profit": take_profit},
            result_json={},
            live=False,
        )
    )
    await session.commit()
    return order
