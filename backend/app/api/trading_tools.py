import asyncio
import hashlib
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.db.models import OrderSubmission, PendingOrder, RunLog, StrategyConfig
from app.deps import get_db_session, get_trading_desk_client
from app.services.execution_accounting import inventory_cycles, submission_orders
from app.services.execution_preview import preview
from app.services.fill_ledger import account_key, cached_fills, history_status, utc
from app.services.trading_controls import RiskPolicy, daily_realized, policy

router = APIRouter(prefix="/api/tools", tags=["trading-tools"])


@router.get("/preview")
async def order_preview(
    token_id: str,
    side: str = Query(pattern="^(buy|sell)$"),
    amount: float = Query(gt=0, allow_inf_nan=False),
    client=Depends(get_trading_desk_client),
):
    try:
        return await preview(client, token_id, side, amount)
    except Exception as error:
        raise HTTPException(502, "Execution preview unavailable") from error


@router.get("/risk")
async def get_risk(session=Depends(get_db_session)):
    return (await policy(session)).model_dump()


@router.put("/risk")
async def set_risk(body: RiskPolicy, session=Depends(get_db_session)):
    from app.services.submission_intents import submission_lock

    async with submission_lock:
        row = await session.scalar(select(StrategyConfig).where(StrategyConfig.strategy_key == "risk_policy"))
        if row is None:
            row = StrategyConfig(strategy_key="risk_policy", config_json=body.model_dump())
            session.add(row)
        else:
            row.config_json = body.model_dump()
        session.add(
            RunLog(
                strategy_key="risk", action="policy_update", payload_json=body.model_dump(), result_json={}, live=False
            )
        )
        await session.commit()
    return body.model_dump()


class Watch(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    token_id: str = Field(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9_-]+$")
    label: str = Field(min_length=1, max_length=250)
    condition_id: str | None = Field(None, max_length=200)
    above: float | None = Field(None, ge=0, le=1)
    below: float | None = Field(None, ge=0, le=1)
    max_spread: float | None = Field(None, ge=0, le=1)
    min_depth: float | None = Field(None, ge=0)
    ending_within_hours: float | None = Field(None, gt=0, le=720)


def watch_key(key, token):
    return "watch:" + hashlib.sha256(f"{key}|{token}".encode()).hexdigest()


@router.get("/watches")
async def get_watches(session=Depends(get_db_session), client=Depends(get_trading_desk_client)):
    key = account_key(client)
    rows = (await session.scalars(select(StrategyConfig).where(StrategyConfig.strategy_key.like("watch:%")))).all()
    return [r.config_json["watch"] for r in rows if r.config_json.get("account") == key]


@router.put("/watches")
async def set_watch(body: Watch, session=Depends(get_db_session), client=Depends(get_trading_desk_client)):
    key = account_key(client)
    rows = await get_watches(session, client)
    if len(rows) >= 50 and body.token_id not in {r["token_id"] for r in rows}:
        raise HTTPException(409, "Watchlist is limited to 50 outcomes")
    row = await session.scalar(
        select(StrategyConfig).where(StrategyConfig.strategy_key == watch_key(key, body.token_id))
    )
    data = dict(account=key, watch=body.model_dump(), triggered=[])
    if row is None:
        session.add(StrategyConfig(strategy_key=watch_key(key, body.token_id), config_json=data))
    else:
        row.config_json = data
    await session.commit()
    return body.model_dump()


@router.delete("/watches/{token}")
async def delete_watch(token: str, session=Depends(get_db_session), client=Depends(get_trading_desk_client)):
    row = await session.scalar(
        select(StrategyConfig).where(StrategyConfig.strategy_key == watch_key(account_key(client), token))
    )
    if row:
        await session.delete(row)
        await session.commit()
    return {"deleted": True}


@router.get("/alerts")
async def alerts(session=Depends(get_db_session), client=Depends(get_trading_desk_client)):
    key = account_key(client)
    rows = (
        await session.scalars(
            select(RunLog).where(RunLog.action == "watch_alert").order_by(RunLog.id.desc()).limit(500)
        )
    ).all()
    return [
        dict(id=r.id, created_at=utc(r.created_at).isoformat(), **r.result_json)
        for r in rows
        if r.payload_json.get("account") == key
    ][:100]


class CashFlow(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    reference: str = Field(min_length=8, max_length=100)
    amount: float = Field(allow_inf_nan=False)
    note: str = Field(min_length=1, max_length=250)
    occurred_at: datetime


@router.post("/cash-flows")
async def add_cash_flow(body: CashFlow, session=Depends(get_db_session), client=Depends(get_trading_desk_client)):
    if body.amount == 0 or body.occurred_at.tzinfo is None:
        raise HTTPException(422, "A nonzero signed amount and timezone-aware date are required")
    key = account_key(client)
    from app.services.submission_intents import submission_lock

    async with submission_lock:
        rows = (await session.scalars(select(RunLog).where(RunLog.action == "cash_flow"))).all()
        data = body.model_dump(mode="json")
        saved = next(
            (
                r
                for r in rows
                if r.payload_json.get("account") == key and r.result_json.get("reference") == body.reference
            ),
            None,
        )
        if saved:
            if saved.result_json != data:
                raise HTTPException(409, "Cash-flow reference already used with different terms")
        else:
            session.add(
                RunLog(
                    strategy_key="account",
                    action="cash_flow",
                    payload_json={"account": key},
                    result_json=data,
                    live=False,
                )
            )
            await session.commit()
    return data


@router.get("/performance")
async def performance(session=Depends(get_db_session), client=Depends(get_trading_desk_client)):
    fills = await cached_fills(client, session)
    status = await history_status(client, session)
    cycles = inventory_cycles(fills)
    linked = submission_orders((await session.scalars(select(OrderSubmission))).all())
    strategies = {}
    for f in fills:
        info = linked.get(f.order_id)
        name = info["submission"].operation if info else "unattributed"
        group = strategies.setdefault(name, dict(fills=0, notional=0, fees=0))
        group["fills"] += 1
        group["notional"] += float(f.size) * float(f.price)
        group["fees"] = group["fees"] + float(f.fee) if group["fees"] is not None and f.fee is not None else None
    strategy_results = {}
    for cycle in cycles:
        names = {
            linked[f.order_id]["submission"].operation if f.order_id in linked else "unattributed"
            for f in cycle["fills"]
            if f.side == "BUY"
        }
        name = next(iter(names)) if len(names) == 1 else "mixed or incomplete acquisition"
        entry = strategy_results.setdefault(name, {"gross_realized": 0.0, "net_realized": 0.0, "cycles": 0})
        entry["cycles"] += 1
        valid_cycle = status["history_complete"] and cycle["basis_complete"] and not cycle["time_ambiguous"]
        entry["gross_realized"] = (
            entry["gross_realized"] + float(cycle["gross_realized"])
            if valid_cycle and entry["gross_realized"] is not None
            else None
        )
        entry["net_realized"] = (
            entry["net_realized"] + float(cycle["net_realized"])
            if valid_cycle and cycle["net_realized"] is not None and entry["net_realized"] is not None
            else None
        )
    valid = status["history_complete"] and all(c["basis_complete"] and not c["time_ambiguous"] for c in cycles)
    realized = sum(float(c["gross_realized"]) for c in cycles) if valid else None
    net = (
        sum(float(c["net_realized"]) for c in cycles)
        if valid and all(c["net_realized"] is not None for c in cycles)
        else None
    )
    holdings = [c for c in cycles if c["quantity"] > 0]

    async def mark(c):
        try:
            result = await asyncio.wait_for(client.last_trade_price(c["token_id"]), timeout=4)
            from app.services.order_rules import decimal_value

            p = decimal_value(result["price"])
            if not 0 <= p <= 1:
                return None
            return float(c["quantity"] * p - c["cost"])
        except Exception:
            return None

    marks = await asyncio.gather(*(mark(c) for c in holdings[:30]))
    flows = (await session.scalars(select(RunLog).where(RunLog.action == "cash_flow"))).all()
    flows = [r.result_json for r in flows if r.payload_json.get("account") == account_key(client)]
    return dict(
        sync=status,
        gross_realized=realized,
        net_realized=net,
        daily_net_realized=await daily_realized(client, session),
        gross_unrealized=sum(marks) if valid and len(holdings) <= 30 and all(p is not None for p in marks) else None,
        estimated_unrealized=True,
        fees=sum(float(f.fee) for f in fills) if all(f.fee is not None for f in fills) else None,
        strategies=strategies,
        strategy_results=strategy_results,
        cash_flows=flows,
        net_recorded_funding=sum(r["amount"] for r in flows),
        closed_cycles=len([c for c in cycles if c["quantity"] == 0]),
        notes=[
            "Trade PnL excludes deposits/withdrawals. Funding is manually recorded and may be incomplete.",
            "Unrealized values use last-trade marks, not executable liquidation quotes. Transfers and redemption are not reconstructed.",
            "Realized results include confirmed sells only; resolution entitlements appear separately in Order History.",
        ],
    )


@router.get("/diagnostics")
async def diagnostics(request: Request, session=Depends(get_db_session), client=Depends(get_trading_desk_client)):
    stream = getattr(request.app.state, "account_stream", None)
    pending = (await session.scalars(select(PendingOrder).where(PendingOrder.status == "OPEN"))).all()
    unresolved = (
        await session.scalars(select(OrderSubmission).where(OrderSubmission.status.not_in(["COMPLETED", "REJECTED"])))
    ).all()
    return dict(
        account_stream=stream.status if stream else "not_started",
        last_account_event=stream.last_event_at if stream else None,
        fill_sync=await history_status(client, session),
        open_orders=len(pending),
        unresolved_submissions=len(unresolved),
        risk=(await policy(session)).model_dump(),
        read_retry_policy="GET only: at most 3 attempts; writes are never automatically retried",
    )


@router.get("/limit-cost")
async def limit_cost(
    token_id: str,
    side: str = Query(pattern="^(buy|sell)$"),
    price: float = Query(gt=0, lt=1, allow_inf_nan=False),
    shares: float = Query(gt=0, allow_inf_nan=False),
    client=Depends(get_trading_desk_client),
):
    from app.services.order_rules import decimal_value as dec

    rate = exponent = fee = None
    try:
        result = await asyncio.wait_for(client.fee_rate(token_id), timeout=8)
        rate, exponent = dec(result["fee_rate"]), dec(result.get("fee_exponent", 1))
        if rate < 0 or not 0 <= exponent <= 10:
            raise ValueError("Invalid fee parameters")
        p, size = dec(price), dec(shares)
        fee = size * rate * (p * (1 - p)) ** exponent
    except Exception:
        fee = None
    value = dec(price) * dec(shares)
    return {
        "notional": float(value),
        "estimated_taker_fee": float(fee) if fee is not None else None,
        "maker_fee": 0,
        "total_if_taker": float(value + fee if side == "buy" else value - fee) if fee is not None else None,
        "fetched_at": datetime.now(UTC).isoformat(),
    }
