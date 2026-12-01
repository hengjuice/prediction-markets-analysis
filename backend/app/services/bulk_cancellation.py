"""Bulk exchange cancellation with per-order fill reconciliation."""

import asyncio
import math

import httpx
from sqlalchemy import select

from app.clients.trading_desk_client import TradingDeskError
from app.db.models import PendingOrder, RunLog
from app.safety import assert_live_confirmed
from app.services.order_lock import serialized_order_update
from app.services.order_reconciliation import normalized_order, order_list, store_open_orders
from app.services.pending_orders import _order_fill_status, apply_order_fill


def _entry(order, status, message, additional_filled_size=0):
    return {
        "id": order.id,
        "clob_order_id": order.clob_order_id,
        "question": order.question,
        "outcome": order.outcome,
        "side": order.side,
        "status": status,
        "message": message,
        "filled_size": order.filled_size,
        "additional_filled_size": additional_filled_size,
    }


def _acknowledged(response, order_id):
    if not isinstance(response, dict):
        return False
    rejected = response.get("not_canceled", response.get("not_cancelled", {}))
    if isinstance(rejected, (dict, list)) and order_id in rejected:
        return False
    cancelled = response.get("canceled", response.get("cancelled"))
    return cancelled is True or (isinstance(cancelled, list) and order_id in cancelled)


async def _finish(client, session, orders, request, action, scope, initial=None):
    entries = list(initial or [])
    warning = None
    try:
        response = await asyncio.wait_for(request(), timeout=10)
    except (TradingDeskError, httpx.HTTPError, TimeoutError):
        response = None
        warning = "The exchange cancellation request failed or timed out. Individual order states were checked; verify unresolved orders before retrying."

    semaphore = asyncio.Semaphore(5)

    async def read(order):
        async with semaphore:
            try:
                return await asyncio.wait_for(client.get_order(order.clob_order_id), timeout=5)
            except (TradingDeskError, httpx.HTTPError, TimeoutError):
                return None

    # Bound the entire verification stage, not five seconds per group of
    # orders, so a large batch cannot stall the shared monitor for minutes.
    tasks = [asyncio.create_task(read(order)) for order in orders]
    if tasks:
        try:
            done, pending = await asyncio.wait(tasks, timeout=5)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            states = [task.result() if task in done and not task.cancelled() else None for task in tasks]
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
    else:
        states = []
    for order, state in zip(orders, states, strict=False):
        if not isinstance(state, dict):
            entries.append(
                _entry(order, "unconfirmed", "Cannot verify final fills; local order left open for reconciliation")
            )
            continue
        try:
            filled, cancelled, matched = _order_fill_status(state, order.size)
            if not math.isfinite(matched) or matched < 0:
                raise ValueError("Invalid fill size")
        except (ValueError, TypeError, ArithmeticError):
            entries.append(
                _entry(order, "unconfirmed", "Exchange returned an invalid matched quantity; local order left open")
            )
            continue
        # A cancellation acknowledgment alone cannot establish how many
        # shares filled. Keep unknown inventory out of position accounting.
        has_matched = any(
            state.get(key) is not None for key in ("size_matched", "matched_size", "filled_size", "matchedAmount")
        )
        if not filled and not has_matched:
            entries.append(_entry(order, "unconfirmed", "Final matched quantity unavailable; local order left open"))
            continue
        cancelled = cancelled or _acknowledged(response, order.clob_order_id)
        previous_filled = order.filled_size or 0
        await apply_order_fill(session, order, filled, cancelled, matched)
        additional = max(0, (order.filled_size or 0) - previous_filled)
        if order.status == "FILLED":
            entries.append(_entry(order, "filled", "Order filled before cancellation completed", additional))
        elif order.status == "CANCELLED":
            entries.append(_entry(order, "cancelled", "Cancellation confirmed; observed fills reconciled", additional))
        else:
            rejected = (
                response.get("not_canceled", response.get("not_cancelled", {})) if isinstance(response, dict) else {}
            )
            reason = (
                str(rejected.get(order.clob_order_id))
                if isinstance(rejected, dict) and order.clob_order_id in rejected
                else "Exchange did not confirm cancellation; order remains open"
            )
            entries.append(_entry(order, "not_cancelled", reason, additional))
    counts = {
        key: sum(row["status"] == key for row in entries)
        for key in ("cancelled", "filled", "not_cancelled", "unconfirmed", "not_found")
    }
    report = {"results": entries, "counts": counts, "warning": warning}
    session.add(RunLog(strategy_key="manual_cancel", action=action, payload_json=scope, result_json=report, live=True))
    await session.commit()
    return report


@serialized_order_update
async def cancel_selected_orders(client, session, order_ids: list[int], confirm: bool):
    assert_live_confirmed(confirm)
    ids = list(dict.fromkeys(order_ids))
    rows = (await session.scalars(select(PendingOrder).where(PendingOrder.id.in_(ids)))).all()
    by_id = {row.id: row for row in rows}
    active, initial = [], []
    for order_id in ids:
        row = by_id.get(order_id)
        if row is None:
            initial.append(
                {
                    "id": order_id,
                    "clob_order_id": None,
                    "question": f"Order #{order_id}",
                    "outcome": "",
                    "side": "",
                    "status": "not_found",
                    "message": "Local order not found",
                    "filled_size": 0,
                    "additional_filled_size": 0,
                }
            )
        elif row.status == "OPEN":
            active.append(row)
        else:
            status = "filled" if row.status == "FILLED" else "cancelled"
            initial.append(_entry(row, status, "Order was already closed; no cancellation submitted"))

    async def request():
        if not active:
            return {"canceled": []}
        return await client.cancel_batch([row.clob_order_id for row in active])

    return await _finish(client, session, active, request, "cancel_selected", {"order_ids": ids}, initial)


@serialized_order_update
async def cancel_market_orders(client, session, market: str, asset_id: str | None, confirm: bool):
    assert_live_confirmed(confirm)
    # Discover exchange orders within the scope before cancellation so orders
    # created outside this application also get final-state reconciliation.
    raw = order_list(await asyncio.wait_for(client.list_open_orders(market=market, asset_id=asset_id), timeout=5))
    scoped = []
    for value in raw:
        if not isinstance(value, dict):
            raise ValueError("Cannot verify market order scope")
        condition = value.get("market") or value.get("condition_id")
        token = value.get("asset_id") or value.get("token_id")
        if condition and str(condition) != market:
            raise ValueError("Exchange returned an order outside the requested market")
        if asset_id and str(token) != asset_id:
            raise ValueError("Exchange returned an order outside the requested outcome")
        normalized_order({**value, "market": market})
        scoped.append({**value, "market": market})
    await store_open_orders(session, scoped)
    query = select(PendingOrder).where(PendingOrder.status == "OPEN", PendingOrder.condition_id == market)
    if asset_id:
        query = query.where(PendingOrder.token_id == asset_id)
    orders = (await session.scalars(query)).all()
    return await _finish(
        client,
        session,
        orders,
        lambda: client.cancel_market(market, asset_id=asset_id),
        "cancel_market",
        {"market": market, "asset_id": asset_id},
    )
