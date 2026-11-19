"""Account-scoped confirmed executions and restart-safe cursor traversal."""

import asyncio
import hashlib
import logging
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select

from app.config import get_settings
from app.db.models import ExecutionFill, FillSyncState, OrderSubmission, PendingOrder
from app.services.order_rules import decimal_value

logger = logging.getLogger(__name__)
sync_lock = asyncio.Lock()
TERMINAL_CURSORS = {None, "", "LTE=", "-1"}


def account_key(client):
    http_client = getattr(client, "_client", None)
    base = str(
        getattr(client, "_ledger_base_url", None) or getattr(http_client, "base_url", None) or get_settings().base_url
    ).rstrip("/")
    email = str(getattr(client, "email", None) or get_settings().user_email or "").casefold()
    if not email:
        raise ValueError("A configured account identity is required for execution history")
    return hashlib.sha256(f"{base}|{email}".encode()).hexdigest()


def utc(value):
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def match_time(raw):
    value = raw.get("match_time") or raw.get("timestamp")
    if value is None:
        raise ValueError("Execution time missing")
    try:
        return datetime.fromtimestamp(float(value), UTC)
    except (ValueError, TypeError, OverflowError, OSError):
        try:
            return utc(datetime.fromisoformat(str(value).replace("Z", "+00:00")))
        except ValueError:
            raise ValueError("Invalid execution time") from None


def identity(leg):
    return {
        hashlib.sha256(f"{field}:{str(leg[field]).casefold()}".encode()).hexdigest()
        for field in ("owner", "maker_address")
        if leg.get(field)
    }


def known_order_ids(submissions, pending):
    ids = {row.clob_order_id for row in pending}
    for row in submissions:
        if row.exchange_order_id:
            ids.add(row.exchange_order_id)
        for request in row.exchange_requests_json or []:
            response = request.get("response") or {}
            if isinstance(response, dict):
                value = response.get("clob_order_id") or response.get("order_id") or response.get("orderID")
                if value:
                    ids.add(str(value))
    return ids


def normalize_page(trades, key, known_ids, identities):
    """Never use the taker's total size for a maker's individual fill."""
    identities = set(identities)
    for trade in trades:
        if (
            not isinstance(trade, dict)
            or str(trade.get("status")).upper() != "CONFIRMED"
            or str(trade.get("trader_side")).upper() != "MAKER"
        ):
            continue
        legs = trade.get("maker_orders") or []
        if not isinstance(legs, list):
            continue
        for leg in legs:
            if isinstance(leg, dict) and (len(legs) == 1 or str(leg.get("order_id")) in known_ids):
                identities.update(identity(leg))
    fills, skipped = [], 0
    for trade in trades:
        if not isinstance(trade, dict):
            skipped += 1
            continue
        if str(trade.get("status")).upper() != "CONFIRMED":
            continue
        try:
            trade_id = trade.get("id") or trade.get("trade_id")
            if not trade_id:
                raise ValueError("Trade identity missing")
            when = match_time(trade)
            role = str(trade.get("trader_side") or "").upper()
            if role == "TAKER":
                legs = [
                    {
                        "order_id": trade.get("taker_order_id") or trade.get("order_id"),
                        "asset_id": trade.get("asset_id"),
                        "side": trade.get("side"),
                        "matched_amount": trade.get("size"),
                        "price": trade.get("price"),
                        "outcome": trade.get("outcome"),
                    }
                ]
            elif role == "MAKER":
                candidates = trade.get("maker_orders") or []
                if not isinstance(candidates, list):
                    raise ValueError("Invalid maker legs")
                legs = [
                    leg
                    for leg in candidates
                    if isinstance(leg, dict) and (str(leg.get("order_id")) in known_ids or identity(leg) & identities)
                ]
                if not legs:
                    raise ValueError("Cannot identify this account's maker leg")
            else:
                raise ValueError("Unknown trader role")
            grouped = {}
            for leg in legs:
                order_id, token = leg.get("order_id"), leg.get("asset_id")
                side = str(leg.get("side") or "").upper()
                size, price = decimal_value(leg.get("matched_amount")), decimal_value(leg.get("price"))
                if not order_id or not token or side not in {"BUY", "SELL"} or size <= 0 or not 0 <= price <= 1:
                    raise ValueError("Invalid fill")
                group = grouped.setdefault(
                    (str(order_id), str(token), side),
                    {"size": Decimal(0), "notional": Decimal(0), "outcome": leg.get("outcome")},
                )
                group["size"] += size
                group["notional"] += size * price
            fee_source = str(trade.get("fee_source") or "api")
            try:
                fee = decimal_value(trade["fee"]) if trade.get("fee") is not None else None
            except (ValueError, TypeError, ArithmeticError):
                fee = None  # Invalid fee data cannot erase an otherwise valid execution.
                fee_source += ":unavailable"
            if fee_source.casefold() in {"estimated", "estimate", "model"}:
                fee = None
            total = sum((row["notional"] for row in grouped.values()), Decimal(0))
            size_total = sum((row["size"] for row in grouped.values()), Decimal(0))
            remaining_fee = fee
            for index, ((order_id, token, side), group) in enumerate(sorted(grouped.items())):
                allocated = None
                if fee is not None:
                    weight = group["notional"] / total if total else group["size"] / size_total
                    allocated = remaining_fee if index == len(grouped) - 1 else fee * weight
                    remaining_fee -= allocated
                fill_key = hashlib.sha256(f"{key}|{trade_id}|{role}|{order_id}|{token}|{side}".encode()).hexdigest()
                fills.append(
                    dict(
                        fill_key=fill_key,
                        account_key=key,
                        trade_id=str(trade_id),
                        order_id=order_id,
                        token_id=token,
                        condition_id=str(trade.get("market") or trade.get("condition_id") or "") or None,
                        side=side,
                        role=role,
                        size=str(group["size"]),
                        price=str(group["notional"] / group["size"]),
                        fee=str(allocated) if allocated is not None else None,
                        fee_source=fee_source + (":allocated" if len(grouped) > 1 else ""),
                        outcome=group["outcome"],
                        matched_at=when,
                        raw_json=trade,
                    )
                )
        except (ValueError, TypeError, ArithmeticError):
            skipped += 1
    return fills, skipped, sorted(identities)


async def sync_fill_page(client, session, force=False):
    async with sync_lock:
        key = account_key(client)
        state = await session.get(FillSyncState, key)
        now = datetime.now(UTC)
        if state is None:
            state = FillSyncState(
                account_key=key,
                status="SCANNING",
                seen_cursors_json=[],
                maker_identities_json=[],
                skipped_count=0,
                page_count=0,
            )
            session.add(state)
            await session.commit()
        if (
            state.status == "IDLE"
            and state.last_complete_at
            and not force
            and (now - utc(state.last_complete_at)).total_seconds() < 60
        ):
            return "IDLE"
        if state.next_cursor is None and state.status != "SCANNING":
            state.seen_cursors_json, state.skipped_count, state.page_count = [], 0, 0
        state.status, state.last_attempt_at, state.error = "SCANNING", now, None
        cursor = state.next_cursor
        await session.commit()  # Expose in-progress status before upstream I/O.
        try:
            response = await asyncio.wait_for(
                client.trade_history(**({"next_cursor": cursor} if cursor else {})), timeout=10
            )
            if not isinstance(response, dict) or not isinstance(response.get("trades"), list):
                raise ValueError("Unsupported trade-history response")
            next_cursor = response.get("next_cursor")
            if next_cursor is not None and not isinstance(next_cursor, str):
                raise ValueError("Invalid trade-history cursor")
            marker = cursor or "__start__"
            seen = [*state.seen_cursors_json, marker]
            if next_cursor not in TERMINAL_CURSORS and next_cursor in seen:
                state.next_cursor, state.seen_cursors_json = None, []
                raise ValueError("Pagination repeated a cursor; history is incomplete")
            pending = (await session.scalars(select(PendingOrder))).all()
            submissions = (await session.scalars(select(OrderSubmission))).all()
            normalized, skipped, identities = normalize_page(
                response["trades"], key, known_order_ids(submissions, pending), state.maker_identities_json
            )
            # Query once per page; duplicate rows/pages update the same fill,
            # never increment an aggregate or replay a position mutation.
            existing = {
                row.fill_key: row
                for row in (
                    await session.scalars(
                        select(ExecutionFill).where(ExecutionFill.fill_key.in_([row["fill_key"] for row in normalized]))
                    )
                ).all()
            }
            for values in normalized:
                row = existing.get(values["fill_key"])
                if row is None:
                    row = ExecutionFill(**values)
                    session.add(row)
                    existing[row.fill_key] = row
                else:
                    # Confirmed executions may gain a settlement fee later.
                    # Do not turn a known fee back into an unavailable estimate.
                    for field, value in values.items():
                        if field in {"fee", "fee_source"} and values["fee"] is None and row.fee is not None:
                            continue
                        setattr(row, field, value)
            state.skipped_count += skipped
            state.page_count += 1
            state.maker_identities_json = identities
            if next_cursor in TERMINAL_CURSORS:
                state.next_cursor, state.seen_cursors_json, state.status = None, [], "IDLE"
                state.last_complete_at = now
            else:
                state.next_cursor, state.seen_cursors_json = next_cursor, seen
            await session.commit()
            return state.status
        except asyncio.CancelledError:
            await session.rollback()
            raise
        except Exception as error:
            reset = isinstance(error, ValueError) and "repeated a cursor" in str(error)
            await session.rollback()
            state = await session.get(FillSyncState, key, populate_existing=True)
            state.status, state.error, state.last_attempt_at = (
                "ERROR",
                f"Fill sync failed: {type(error).__name__}. Cached fills retained.",
                now,
            )
            if reset:
                state.next_cursor, state.seen_cursors_json = None, []
                state.error = "Pagination repeated a cursor; history is incomplete"
            await session.commit()
            logger.warning("Confirmed fill sync failed (%s)", type(error).__name__)
            return "ERROR"


async def cached_fills(client, session):
    return (
        await session.scalars(
            select(ExecutionFill)
            .where(ExecutionFill.account_key == account_key(client))
            .order_by(ExecutionFill.matched_at, ExecutionFill.fill_key)
        )
    ).all()


async def cached_history(client, session):
    fills = await cached_fills(client, session)
    return {
        "trades": [
            dict(
                id=row.fill_key,
                order_id=row.order_id,
                asset_id=row.token_id,
                market=row.condition_id,
                side=row.side,
                size=row.size,
                price=row.price,
                fee=row.fee,
                outcome=row.outcome,
                match_time=str(utc(row.matched_at).timestamp()),
                status="CONFIRMED",
            )
            for row in fills
        ]
    }


async def history_status(client, session):
    key = account_key(client)
    state = await session.get(FillSyncState, key)
    if state is None:
        return {
            "status": "WAITING",
            "history_complete": False,
            "last_complete_at": None,
            "error": None,
            "skipped_count": 0,
            "page_count": 0,
        }
    return {
        "status": state.status,
        "history_complete": bool(state.last_complete_at and state.skipped_count == 0 and state.status != "ERROR"),
        "last_complete_at": utc(state.last_complete_at).isoformat() if state.last_complete_at else None,
        "error": state.error,
        "skipped_count": state.skipped_count,
        "page_count": state.page_count,
    }
