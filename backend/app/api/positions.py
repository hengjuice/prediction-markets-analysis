from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.trading_desk_client import TradingDeskClient, TradingDeskError
from app.db.models import Position as PositionRow
from app.db.models import RunLog
from app.deps import get_db_session, get_trading_desk_client
from app.safety import assert_live_confirmed
from app.schemas.position import ExitRequest, OpenPositionRequest, RiskAdjustRequest
from app.services import market_parsing
from app.services.managed_positions import Position, enter_positions, manual_exit
from app.services.order_lock import serialized_order_update
from app.services.order_submission import dollar_shares, submit_sell
from app.services.pending_orders import place_exit_limit_order, place_open_limit_order
from app.services.quotes import get_quote
from app.services.submission_intents import execute_submission

router = APIRouter(prefix="/api/positions", tags=["positions"])


def _serialize(row: PositionRow) -> dict:
    return {
        "id": row.id,
        "token_id": row.token_id,
        "condition_id": row.condition_id,
        "strategy": row.strategy,
        "team": row.team,
        "question": row.question,
        "entry_price": row.entry_price,
        "entry_price_source": row.entry_price_source,
        "exit_price_source": row.exit_price_source,
        "entry_fee_basis": row.entry_fee_basis,
        "pnl_basis": "gross_before_fees",
        "shares": row.shares,
        "status": row.status,
        "trailing_stop": row.trailing_stop,
        "trailing_high_water": row.trailing_high_water,
        "stop_loss_enabled": row.stop_loss_enabled,
        "take_profit_enabled": row.take_profit_enabled,
        "stop_loss": row.stop_loss,
        "take_profit": row.take_profit,
        "close_by": row.close_by.isoformat() if row.close_by else None,
        "opened_at": row.opened_at.isoformat() if row.opened_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "closed_at": row.closed_at.isoformat() if row.closed_at else None,
        "closed_reason": row.closed_reason,
        "exit_price": row.exit_price,
    }


def _serialize_pending(order) -> dict:
    return {
        "id": order.id,
        "clob_order_id": order.clob_order_id,
        "token_id": order.token_id,
        "side": order.side,
        "price": order.price,
        "size": order.size,
        "status": order.status,
        "purpose": order.purpose,
        "question": order.question,
        "outcome": order.outcome,
        "position_id": order.position_id,
    }


async def _get_open_position_or_404(session: AsyncSession, position_id: int) -> PositionRow:
    row = await session.get(PositionRow, position_id)
    if row is None:
        raise HTTPException(status_code=404, detail="position not found")
    if row.status != "OPEN":
        raise HTTPException(status_code=409, detail=f"position is not open (status={row.status})")
    return row


@router.get("")
async def list_positions(status: str = "open", session: AsyncSession = Depends(get_db_session)) -> list[dict]:
    query = select(PositionRow)
    if status == "open":
        query = query.where(PositionRow.status == "OPEN")
    elif status == "closed":
        query = query.where(PositionRow.status != "OPEN")
    elif status != "all":
        raise HTTPException(status_code=400, detail="status must be one of: open, closed, all")
    rows = (await session.scalars(query.order_by(PositionRow.opened_at.desc()))).all()
    return [_serialize(row) for row in rows]


@router.get("/{position_id}")
async def get_position(position_id: int, session: AsyncSession = Depends(get_db_session)) -> dict:
    row = await session.get(PositionRow, position_id)
    if row is None:
        raise HTTPException(status_code=404, detail="position not found")
    return _serialize(row)


async def _open_position(
    body: OpenPositionRequest,
    session: AsyncSession = Depends(get_db_session),
    client: TradingDeskClient = Depends(get_trading_desk_client),
) -> dict:
    assert_live_confirmed(body.confirm)

    if body.side == "sell":
        try:
            return await submit_sell(client, session, body)
        except TradingDeskError as error:
            raise HTTPException(502, f"sell failed: {error.body}") from error

    if body.order_type == "limit":
        try:
            order = await place_open_limit_order(
                client,
                session,
                token_id=body.token_id,
                condition_id=body.condition_id,
                question=body.question,
                outcome=body.outcome,
                price=body.limit_price,
                size=dollar_shares(body.stake, body.limit_price) if body.stake is not None else body.shares,
                stop_loss_enabled=body.stop_loss_enabled,
                take_profit_enabled=body.take_profit_enabled,
                stop_loss=body.stop_loss,
                take_profit=body.take_profit,
                trailing_stop=body.trailing_stop,
                time_in_force=body.time_in_force,
                expiration=body.expiration,
            )
        except TradingDeskError as error:
            raise HTTPException(status_code=502, detail=f"limit order failed: {error.body}") from error
        return {"pending": True, **_serialize_pending(order)}

    stake = body.stake
    if stake is None:
        # Market orders only accept a dollar amount; approximate one from the
        # requested share count using the current best ask (fall back to the
        # last trade price if the book has no asks right now).
        quote = await get_quote(client, body.token_id, "buy", body.shares)
        reference_price = quote["best_ask"] or quote["last_price"]
        if not reference_price:
            raise HTTPException(
                status_code=502, detail="no reference price available to convert shares to a dollar amount"
            )
        stake = round(body.shares * reference_price, 2)

    try:
        estimate = await client.price_estimate(body.token_id, "buy", stake, "FOK")
        entry_price = market_parsing.number(estimate, "price", "estimated_price", "execution_price")
    except (TradingDeskError, ValueError) as error:
        raise HTTPException(status_code=502, detail=f"unable to price {body.token_id}: {error}") from error

    position = Position(
        team=f"{body.question} [{body.outcome}]",
        question=body.question,
        token_id=body.token_id,
        entry_price=entry_price,
        shares=0,
        condition_id=body.condition_id,
    )
    try:
        entered = await enter_positions(
            client,
            session,
            [position],
            stake,
            strategy="managed_manual",
            protection={
                name: getattr(body, name)
                for name in ("stop_loss", "take_profit", "trailing_stop", "stop_loss_enabled", "take_profit_enabled")
                if name in body.model_fields_set and (getattr(body, name) is not None or name == "trailing_stop")
            },
        )
    except TradingDeskError as error:
        raise HTTPException(status_code=502, detail=f"open order failed: {error.body}") from error
    if not entered:
        raise HTTPException(status_code=502, detail="entry did not produce a visible fill")

    row = await session.scalar(select(PositionRow).where(PositionRow.token_id == body.token_id))
    session.add(
        RunLog(
            strategy_key="managed_manual",
            action="open",
            payload_json={"token_id": body.token_id, "condition_id": body.condition_id, "stake": stake},
            result_json={"entry_price": entered[0].entry_price, "shares": entered[0].shares},
            live=True,
        )
    )
    await session.commit()
    return {"pending": False, **_serialize(row)}


async def _exit_position(
    position_id: int,
    body: ExitRequest,
    session: AsyncSession = Depends(get_db_session),
    client: TradingDeskClient = Depends(get_trading_desk_client),
) -> dict:
    assert_live_confirmed(body.confirm)
    row = await _get_open_position_or_404(session, position_id)

    if body.order_type == "limit":
        try:
            order = await place_exit_limit_order(
                client, session, row, body.limit_price, time_in_force=body.time_in_force, expiration=body.expiration
            )
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except TradingDeskError as error:
            raise HTTPException(status_code=502, detail=f"limit order failed: {error.body}") from error
        return {"pending": True, **_serialize_pending(order)}

    try:
        result = await manual_exit(client, session, row)
    except TradingDeskError as error:
        raise HTTPException(status_code=502, detail=f"exit order failed: {error.body}") from error
    session.add(
        RunLog(
            strategy_key=row.strategy,
            action="manual_exit",
            payload_json={"position_id": position_id, "token_id": row.token_id},
            result_json=result if isinstance(result, dict) else {"raw": str(result)},
            live=True,
        )
    )
    await session.commit()
    return {"pending": False, **_serialize(row)}


@router.patch("/{position_id}/risk")
@serialized_order_update
async def adjust_risk(
    position_id: int, body: RiskAdjustRequest, session: AsyncSession = Depends(get_db_session)
) -> dict:
    row = await _get_open_position_or_404(session, position_id)
    if (
        body.stop_loss is None
        and body.take_profit is None
        and "trailing_stop" not in body.model_fields_set
        and body.stop_loss_enabled is None
        and body.take_profit_enabled is None
    ):
        raise HTTPException(status_code=400, detail="provide stop_loss and/or take_profit")
    if "trailing_stop" in body.model_fields_set and body.trailing_stop != row.trailing_stop:
        row.trailing_stop = body.trailing_stop
        row.trailing_high_water = None
    for name in ("stop_loss_enabled", "take_profit_enabled"):
        if name in body.model_fields_set and getattr(body, name) is not None:
            setattr(row, name, getattr(body, name))
    if body.stop_loss is not None:
        row.stop_loss = body.stop_loss
    if body.take_profit is not None:
        row.take_profit = body.take_profit
    await session.commit()
    return _serialize(row)


@router.post("/open")
async def open_position(
    body: OpenPositionRequest,
    session: AsyncSession = Depends(get_db_session),
    client: TradingDeskClient = Depends(get_trading_desk_client),
) -> dict:
    assert_live_confirmed(body.confirm)
    return await execute_submission(
        session,
        client,
        body.request_id,
        "open",
        body.model_dump(mode="json", exclude={"request_id", "confirm"}),
        lambda guarded: _open_position(body, session, guarded),
    )


@router.post("/{position_id}/exit")
async def exit_position(
    position_id: int,
    body: ExitRequest,
    session: AsyncSession = Depends(get_db_session),
    client: TradingDeskClient = Depends(get_trading_desk_client),
) -> dict:
    assert_live_confirmed(body.confirm)
    return await execute_submission(
        session,
        client,
        body.request_id,
        f"exit:{position_id}",
        body.model_dump(mode="json", exclude={"request_id", "confirm"}),
        lambda guarded: _exit_position(position_id, body, session, guarded),
    )
