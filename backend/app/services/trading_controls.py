"""Durable opt-in limits shared by manual and automated submission paths."""

from datetime import UTC, datetime

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.db.models import OrderSubmission, PendingOrder, Position, StrategyConfig
from app.services.execution_accounting import inventory_cycles
from app.services.execution_preview import preview
from app.services.fill_ledger import cached_fills, history_status, utc
from app.services.order_rules import decimal_value as dec


class RiskPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    paused_buys: bool = False
    enabled: bool = False
    max_order_value: float | None = Field(None, gt=0)
    max_market_exposure: float | None = Field(None, gt=0)
    max_total_exposure: float | None = Field(None, gt=0)
    max_open_orders: int | None = Field(None, gt=0)
    max_daily_loss: float | None = Field(None, gt=0)
    max_slippage: float = Field(0.03, ge=0, le=1)
    max_spread: float = Field(0.10, ge=0, le=1)


async def policy(session):
    row = await session.scalar(select(StrategyConfig).where(StrategyConfig.strategy_key == "risk_policy"))
    return RiskPolicy.model_validate(row.config_json if row else {})


async def daily_realized(client, session):
    if not (await history_status(client, session))["history_complete"]:
        return None
    # Recompute the daily realized result, including partial sells, from
    # successive prefix inventories. Unknown acquisition/fees fail closed.
    fills = await cached_fills(client, session)
    day = datetime.now(UTC).date()
    net = 0.0
    prefixes = {}
    for fill in fills:
        token_rows = prefixes.setdefault(fill.token_id, [])
        before = inventory_cycles(token_rows)
        token_rows.append(fill)
        after = inventory_cycles(token_rows)
        if fill.side != "SELL" or utc(fill.matched_at).date() != day:
            continue
        if any(not c["basis_complete"] or c["net_realized"] is None or c["time_ambiguous"] for c in after):
            return None
        net += float(sum(c["net_realized"] for c in after) - sum(c["net_realized"] or 0 for c in before))
    return net


async def check_order(client, session, submission, path, body):
    p = await policy(session)
    buy = str(body.get("side")).lower() == "buy"
    if buy and p.paused_buys:
        raise HTTPException(409, "New buys are paused. Exits and cancellations remain available.")
    requested_slip = submission.request_json.get("max_slippage")
    if not p.enabled and requested_slip is None:
        return
    market = path.endswith("/market")
    amount = dec(body["amount"]) if market else dec(body["size"]) * dec(body["price"])
    token = body["token_id"]
    estimate = None
    if market or p.enabled:
        estimate = await preview(client, token, body["side"], amount if buy or market else dec(body["size"]))
        if market:
            if not estimate["complete"] or estimate["slippage_pct"] is None or estimate["estimated_fee"] is None:
                raise HTTPException(409, "Fresh liquidity and fee data are required; no order was sent")
            cap = (
                min(p.max_slippage, requested_slip)
                if requested_slip is not None and p.enabled
                else requested_slip
                if requested_slip is not None
                else p.max_slippage
            )
            if estimate["slippage_pct"] > cap:
                raise HTTPException(409, "Fresh quote exceeds the slippage tolerance; no order was sent")
    if not p.enabled or not buy:
        return
    if estimate["spread"] is None or estimate["spread"] > p.max_spread:
        raise HTTPException(409, "Spread exceeds the configured risk limit")
    value = float(amount)
    if p.max_order_value is not None and value > p.max_order_value:
        raise HTTPException(409, "Order value exceeds the configured risk limit")
    unresolved = (
        await session.scalars(
            select(OrderSubmission).where(
                OrderSubmission.request_id != submission.request_id,
                OrderSubmission.status.not_in(["COMPLETED", "REJECTED"]),
            )
        )
    ).all()
    if unresolved:
        raise HTTPException(409, "Resolve uncertain submissions before increasing exposure")
    orders = (await session.scalars(select(PendingOrder).where(PendingOrder.status == "OPEN"))).all()
    # Include accepted children of the current strategy batch until local
    # pending-order/position records have been created by its callback.
    children = [
        r
        for r in submission.exchange_requests_json or []
        if r.get("response") and (r.get("body") or {}).get("side") == "buy"
    ]
    if p.max_open_orders is not None and len(orders) + len(children) >= p.max_open_orders:
        raise HTTPException(409, "Outstanding order limit reached")
    positions = (await session.scalars(select(Position).where(Position.status == "OPEN"))).all()
    condition = estimate.get("condition_id") or next(
        (r.condition_id for r in [*positions, *orders] if r.token_id == token and r.condition_id), None
    )
    if p.max_market_exposure is not None and (
        not condition
        or any(not r.condition_id for r in positions)
        or any(not r.condition_id for r in orders if r.side == "buy")
    ):
        raise HTTPException(409, "Market identities are required to verify the market exposure limit")
    market_used = sum(r.shares * r.entry_price for r in positions if r.condition_id == condition)
    market_used += sum(
        max(0, r.size - r.filled_size) * r.price for r in orders if r.side == "buy" and r.condition_id == condition
    )
    exposure = [(r.token_id, r.shares * r.entry_price) for r in positions]
    exposure += [(r.token_id, max(0, r.size - r.filled_size) * r.price) for r in orders if r.side == "buy"]
    local_ids = {r.clob_order_id for r in orders}
    for child in children:
        response = child["response"]
        if response.get("clob_order_id") in local_ids:
            continue
        b = child["body"]
        child_value = float(b.get("amount") or float(b["price"]) * float(b["size"]))
        exposure.append((b["token_id"], child_value))
        # Until a child is linked to local condition metadata, reserve its
        # value conservatively against every market rather than undercount it.
        market_used += child_value
    for cap, used, message in [
        (p.max_market_exposure, market_used, "Market exposure limit exceeded"),
        (p.max_total_exposure, sum(v for _, v in exposure), "Managed portfolio exposure limit exceeded"),
    ]:
        if cap is not None and used + value > cap:
            raise HTTPException(409, message)
    if p.max_daily_loss is not None:
        result = await daily_realized(client, session)
        if result is None or result <= -p.max_daily_loss:
            raise HTTPException(409, "Daily loss limit reached or confirmed daily PnL unavailable")
    cash = await client.balance(asset_type="collateral")
    available = cash.get("available", cash.get("balance"))
    debit = (
        estimate["total"]
        if market
        else (
            value * (1 + estimate["fee_rate"])
            if estimate["fee_rate"] is not None
            and estimate["fee_exponent"] is not None
            and estimate["fee_exponent"] >= 1
            else None
        )
    )
    if available is None or debit is None or dec(available) < dec(debit):
        raise HTTPException(409, "Insufficient verified cash including fee headroom")
