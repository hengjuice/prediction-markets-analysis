from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import RunLog
from app.deps import get_db_session

router = APIRouter(prefix="/api/runs", tags=["runs"])


@router.get("")
async def list_runs(limit: int = 50, session: AsyncSession = Depends(get_db_session)) -> list[dict]:
    rows = (
        await session.scalars(
            select(RunLog).order_by(RunLog.created_at.desc()).limit(limit)
        )
    ).all()
    return [
        {
            "id": row.id,
            "strategy_key": row.strategy_key,
            "action": row.action,
            "payload": row.payload_json,
            "result": row.result_json,
            "live": row.live,
            "created_at": row.created_at.isoformat(),
        }
        for row in rows
    ]
