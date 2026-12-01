"""Submission lookup is read-only with respect to the exchange: never resend."""

import asyncio

import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.trading_desk_client import TradingDeskClient, TradingDeskError
from app.db.models import OrderSubmission
from app.deps import get_db_session, get_trading_desk_client
from app.services.submission_intents import submission_status

router = APIRouter(prefix="/api/submissions", tags=["submissions"])


@router.get("")
async def list_submissions(session: AsyncSession = Depends(get_db_session)) -> list[dict]:
    unresolved = (
        await session.scalars(
            select(OrderSubmission)
            .where(OrderSubmission.status.not_in(["COMPLETED", "REJECTED"]))
            .order_by(OrderSubmission.created_at.desc())
        )
    ).all()
    recent = (
        await session.scalars(
            select(OrderSubmission)
            .where(OrderSubmission.status.in_(["COMPLETED", "REJECTED"]))
            .order_by(OrderSubmission.created_at.desc())
            .limit(10)
        )
    ).all()
    return [submission_status(row) for row in [*unresolved, *recent]]


@router.get("/{request_id}")
async def get_submission(
    request_id: str,
    session: AsyncSession = Depends(get_db_session),
    client: TradingDeskClient = Depends(get_trading_desk_client),
) -> dict:
    row = await session.get(OrderSubmission, request_id)
    if row is None:
        raise HTTPException(404, "No saved submission found; no resend was attempted")
    result = submission_status(row)
    if row.exchange_order_id:
        from app.services.fill_ledger import cached_fills

        fills = [f for f in await cached_fills(client, session) if f.order_id == row.exchange_order_id]
        if fills:
            size = sum(float(f.size) for f in fills)
            result["confirmed_shares"] = size
            result["average_fill_price"] = sum(float(f.size) * float(f.price) for f in fills) / size
            result["message"] += f" Confirmed fills: {size:.6f} shares at average {result['average_fill_price']:.4f}."
            # Fill evidence does not prove local callback completion and never
            # authorizes a resend of an interrupted submission.
    if row.exchange_order_id and row.status not in {"COMPLETED", "REJECTED"}:
        try:
            state = await asyncio.wait_for(client.get_order(row.exchange_order_id), timeout=5)
            if isinstance(state, dict):
                result["exchange_status"] = str(state.get("status") or state.get("order_status") or "Unknown")
        except (TradingDeskError, httpx.HTTPError, TimeoutError):
            result["exchange_status"] = "Unavailable"
    return result
