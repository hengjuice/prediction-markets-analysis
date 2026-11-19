"""Rebuild average-cost inventory and realized results from confirmed fills."""

from collections import defaultdict
from decimal import Decimal, InvalidOperation

from sqlalchemy import select

from app.db.models import ExecutionMarketMetadata, OrderSubmission, PendingOrder, Position
from app.services.fill_ledger import account_key, cached_fills, history_status, utc
from app.services.order_lock import order_state_lock

ZERO = Decimal(0)
EPS = Decimal("0.0000005")


def inventory_cycles(fills):
    grouped = defaultdict(list)
    for fill in fills:
        grouped[fill.token_id].append(fill)
    result = []
    for token, token_fills in grouped.items():
        # API timestamps may only have second resolution. Flag mixed-side
        # ties rather than pretending the inferred within-second order is exact.
        sides_at = defaultdict(set)
        for fill in token_fills:
            sides_at[fill.matched_at].add(fill.side)
        current = None
        for fill in sorted(token_fills, key=lambda f: (utc(f.matched_at), 0 if f.side == "BUY" else 1, f.fill_key)):
            if current is None:
                current = dict(
                    token_id=token,
                    condition_id=fill.condition_id,
                    fills=[],
                    quantity=ZERO,
                    cost=ZERO,
                    entry_fees=ZERO,
                    buy_size=ZERO,
                    buy_value=ZERO,
                    sell_size=ZERO,
                    sell_value=ZERO,
                    gross_realized=ZERO,
                    net_realized=ZERO,
                    fees=ZERO,
                    fees_complete=True,
                    basis_complete=True,
                    time_ambiguous=False,
                    opened_at=fill.matched_at,
                    closed_at=None,
                )
            c = current
            c["fills"].append(fill)
            c["condition_id"] = c["condition_id"] or fill.condition_id
            c["time_ambiguous"] |= len(sides_at[fill.matched_at]) > 1
            size, price = Decimal(fill.size), Decimal(fill.price)
            fee = Decimal(fill.fee) if fill.fee is not None else None
            c["fees_complete"] &= fee is not None
            c["fees"] += fee or ZERO
            if fill.side == "BUY":
                c["quantity"] += size
                c["cost"] += size * price
                c["buy_size"] += size
                c["buy_value"] += size * price
                c["entry_fees"] = c["entry_fees"] + fee if c["entry_fees"] is not None and fee is not None else None
            else:
                c["sell_size"] += size
                c["sell_value"] += size * price
                if size > c["quantity"] + EPS:
                    c["basis_complete"] = False
                matched = min(size, c["quantity"])
                if matched > 0:
                    fraction = matched / c["quantity"]
                    basis = c["cost"] * fraction
                    entry_fee = c["entry_fees"] * fraction if c["entry_fees"] is not None else None
                    sell_fee = fee * matched / size if fee is not None else None
                    gross = matched * price - basis
                    c["gross_realized"] += gross
                    if c["net_realized"] is not None and entry_fee is not None and sell_fee is not None:
                        c["net_realized"] += gross - entry_fee - sell_fee
                    else:
                        c["net_realized"] = None
                    c["quantity"] -= matched
                    c["cost"] -= basis
                    if c["entry_fees"] is not None:
                        c["entry_fees"] -= entry_fee
            if c["quantity"] <= EPS:
                c["quantity"], c["cost"], c["entry_fees"] = ZERO, ZERO, ZERO
                c["closed_at"] = fill.matched_at
                result.append(c)
                current = None
        if current is not None:
            result.append(current)
    return result


def submission_orders(submissions):
    mapping = {}
    for row in submissions:
        placements = [
            request
            for request in row.exchange_requests_json or []
            if request.get("method") == "POST" and request.get("path") in {"/v1/orders", "/v1/orders/market"}
        ]
        for index, request in enumerate(placements):
            response = request.get("response") or {}
            order_id = (
                (response.get("clob_order_id") or response.get("order_id") or response.get("orderID"))
                if isinstance(response, dict)
                else None
            )
            if not order_id and index == len(placements) - 1:
                order_id = row.exchange_order_id
            if order_id:
                mapping[str(order_id)] = {"submission": row, "request": request}
    return mapping


async def apply_confirmed_accounting(client, session):
    from app.services.pending_orders import apply_order_fill

    async with order_state_lock:
        fills = await cached_fills(client, session)
        by_order = defaultdict(list)
        for fill in fills:
            by_order[fill.order_id].append(fill)
        orders = (await session.scalars(select(PendingOrder))).all()
        for order in orders:
            known = by_order.get(order.clob_order_id, [])
            if not known:
                continue
            size = sum((Decimal(fill.size) for fill in known), ZERO)
            value = sum((Decimal(fill.size) * Decimal(fill.price) for fill in known), ZERO)
            order.confirmed_size = float(size)
            order.average_fill_price = float(value / size)
            order.confirmed_fees = (
                float(sum((Decimal(fill.fee) for fill in known), ZERO))
                if all(fill.fee is not None for fill in known)
                else None
            )
            if order.status == "OPEN" and size > Decimal(str(order.filled_size or 0)) + EPS:
                # Reuse the cumulative matched-size checkpoint for active
                # orders only. Initial historical backfills must never replay
                # terminal orders into a newer or already-closed position.
                await apply_order_fill(
                    session,
                    order,
                    order.status == "FILLED" or size >= Decimal(str(order.size)) - EPS,
                    order.status == "CANCELLED",
                    float(size),
                )
        await session.commit()
        status = await history_status(client, session)
        if not status["history_complete"]:
            return
        submissions = (await session.scalars(select(OrderSubmission))).all()
        linked = submission_orders(submissions)
        approved_buys = {order.clob_order_id for order in orders if order.purpose == "open"}
        approved_buys.update(
            order_id
            for order_id, info in linked.items()
            if str(info["request"].get("body", {}).get("side", "")).lower() == "buy"
        )
        latest = {}
        cycles_by_token = defaultdict(list)
        for cycle in inventory_cycles(fills):
            cycles_by_token[cycle["token_id"]].append(cycle)
            previous = latest.get(cycle["token_id"])
            if previous is None or utc(cycle["opened_at"]) >= utc(previous["opened_at"]):
                latest[cycle["token_id"]] = cycle
        positions = (await session.scalars(select(Position))).all()
        for row in positions:
            cycle = latest.get(row.token_id)
            if row.status != "OPEN" and row.closed_at:
                # Match a closed position to the cycle that closed when it did,
                # so a later unrelated cycle on the same token doesn't leave
                # its estimated exit price uncorrected.
                closing = [
                    c
                    for c in cycles_by_token.get(row.token_id, [])
                    if c["closed_at"] and abs((utc(row.closed_at) - utc(c["closed_at"])).total_seconds()) <= 300
                ]
                if closing:
                    cycle = min(closing, key=lambda c: abs((utc(row.closed_at) - utc(c["closed_at"])).total_seconds()))
            if cycle is None or not cycle["basis_complete"] or cycle["time_ambiguous"]:
                continue
            buys = [fill for fill in cycle["fills"] if fill.side == "BUY"]
            if not buys or any(fill.order_id not in approved_buys for fill in buys):
                continue  # External/unrelated acquisitions do not become managed.
            if row.status == "OPEN" and cycle["quantity"] > EPS:
                if abs(cycle["quantity"] - Decimal(str(row.shares))) <= EPS:
                    row.entry_price = float(cycle["cost"] / cycle["quantity"])
                    row.entry_price_source = "confirmed_fills"
                    row.entry_fee_basis = float(cycle["entry_fees"]) if cycle["entry_fees"] is not None else None
            elif row.status != "OPEN" and cycle["closed_at"] and cycle["sell_size"] > 0:
                if row.closed_at and abs((utc(row.closed_at) - utc(cycle["closed_at"])).total_seconds()) <= 300:
                    row.entry_price = float(cycle["buy_value"] / cycle["buy_size"])
                    row.entry_price_source = "confirmed_fills"
                    row.exit_price = float(cycle["sell_value"] / cycle["sell_size"])
                    row.exit_price_source = "confirmed_fills"
        await session.commit()


async def context(client, session):
    key = account_key(client)
    pending = (await session.scalars(select(PendingOrder))).all()
    positions = (await session.scalars(select(Position))).all()
    submissions = (await session.scalars(select(OrderSubmission))).all()
    metadata = {
        row.condition_id: row.data_json
        for row in (
            await session.scalars(select(ExecutionMarketMetadata).where(ExecutionMarketMetadata.account_key == key))
        ).all()
    }
    labels = {row.token_id: row.question for row in positions}
    labels.update({row.token_id: row.question for row in pending})
    return pending, positions, submission_orders(submissions), metadata, labels


def market_label(token, condition, metadata, labels):
    detail = metadata.get(condition, {})
    return str(detail.get("question") or labels.get(token) or f"Token {token[:16]}")


async def execution_report(client, session, limit=50, offset=0):
    fills = await cached_fills(client, session)
    pending, positions, linked, metadata, labels = await context(client, session)
    by_order = defaultdict(list)
    for fill in fills:
        by_order[fill.order_id].append(fill)
    orders = []
    for order_id, items in by_order.items():
        size = sum((Decimal(fill.size) for fill in items), ZERO)
        value = sum((Decimal(fill.size) * Decimal(fill.price) for fill in items), ZERO)
        avg = value / size
        fee = sum((Decimal(fill.fee) for fill in items), ZERO) if all(fill.fee is not None for fill in items) else None
        info = linked.get(order_id, {})
        request = info.get("request", {})
        body = request.get("body") or {}
        quote = request.get("quote") or {}
        reference = body.get("price") if request.get("path") == "/v1/orders" else quote.get("price")
        reference_type = "limit" if body.get("price") is not None else "estimate" if reference is not None else None
        if reference is None:
            local = next((row for row in pending if row.clob_order_id == order_id), None)
            if local:
                reference, reference_type = local.price, "limit"
        try:
            reference = Decimal(str(reference)) if reference is not None else None
            if reference is not None and (not reference.is_finite() or not 0 < reference <= 1):
                reference = None
        except (InvalidOperation, ValueError, TypeError):
            reference = None
        slippage = (
            ((avg - reference) if items[0].side == "BUY" else (reference - avg)) / reference if reference else None
        )
        first, last = min(items, key=lambda f: utc(f.matched_at)), max(items, key=lambda f: utc(f.matched_at))
        orders.append(
            dict(
                order_id=order_id,
                token_id=first.token_id,
                side=first.side.lower(),
                market=market_label(first.token_id, first.condition_id, metadata, labels),
                outcome=first.outcome,
                shares=float(size),
                average_price=float(avg),
                notional=float(value),
                fees=float(fee) if fee is not None else None,
                net_cash=float(-value - fee if first.side == "BUY" else value - fee) if fee is not None else None,
                fill_count=len(items),
                first_fill_at=utc(first.matched_at).isoformat(),
                last_fill_at=utc(last.matched_at).isoformat(),
                reference_price=float(reference) if reference is not None else None,
                reference_type=reference_type,
                quote_amount=quote.get("amount"),
                slippage_pct=float(slippage) if slippage is not None else None,
            )
        )
    orders.sort(key=lambda row: (row["last_fill_at"], row["order_id"]), reverse=True)
    return {
        "orders": orders[offset : offset + limit],
        "total_orders": len(orders),
        "total_fills": len(fills),
        "limit": limit,
        "offset": offset,
        "sync": await history_status(client, session),
    }


async def closed_execution_rows(client, session):
    fills = await cached_fills(client, session)
    _, positions, _, metadata, labels = await context(client, session)
    coverage = await history_status(client, session)
    cycles = inventory_cycles(fills)
    latest = {
        token: max((c for c in cycles if c["token_id"] == token), key=lambda c: utc(c["opened_at"]))
        for token in {c["token_id"] for c in cycles}
    }
    by_token = {row.token_id: row for row in positions}
    rows = []
    for c in cycles:
        detail = metadata.get(c["condition_id"], {})
        tokens = detail.get("tokens") or []
        winners = [token for token in tokens if isinstance(token, dict) and token.get("winner") is True]
        resolved = bool(detail.get("closed") and winners)
        holding = c["quantity"] > EPS
        if holding and not resolved:
            continue
        result = None
        close_type = "Exited early"
        settlement = ZERO
        if holding:
            won = any(str(token.get("token_id")) == c["token_id"] for token in winners)
            settlement = c["quantity"] if won else ZERO
            close_type, result = "Resolved", "WON" if won else "LOST"
        row = by_token.get(c["token_id"])
        if (
            not holding
            and c is latest[c["token_id"]]
            and row
            and row.status != "OPEN"
            and row.closed_at
            and abs((utc(row.closed_at) - utc(c["closed_at"])).total_seconds()) <= 300
        ):
            close_type = row.closed_reason or close_type
        gross = c["sell_value"] + settlement - c["buy_value"]
        basis_complete = bool(c["basis_complete"] and coverage["history_complete"])
        net = gross - c["fees"] if basis_complete and c["fees_complete"] else None
        exit_price = (
            (settlement / c["quantity"] if holding else c["sell_value"] / c["sell_size"])
            if (c["quantity"] if holding else c["sell_size"])
            else None
        )
        closed = c["closed_at"] or (row.closed_at if row and row.status != "OPEN" else None)
        rows.append(
            dict(
                market=market_label(c["token_id"], c["condition_id"], metadata, labels),
                outcome=c["fills"][0].outcome or "Unknown",
                shares=float(c["buy_size"]),
                entry=float(c["buy_value"] / c["buy_size"]) if c["buy_size"] else 0,
                exit=float(exit_price) if exit_price is not None else None,
                close_type=close_type,
                result=result,
                pnl=float(net) if net is not None else None,
                gross_pnl=float(gross) if basis_complete else None,
                fees=float(c["fees"]) if c["fees_complete"] else None,
                pnl_pct=float(net / c["buy_value"]) if net is not None and c["buy_value"] else None,
                closed_at=utc(closed).isoformat() if closed else None,
                basis_complete=basis_complete,
                time_order_ambiguous=c["time_ambiguous"],
                settlement_value=float(settlement) if holding else None,
                price_source="confirmed_fills" if not holding else "confirmed_fills_and_resolution",
            )
        )
    return rows
