"""Trading defaults: the order ticket's default amount, stop-loss and
take-profit, and the position monitor's refresh interval.

The config is stored under the historical key ``managed_team_bets`` so
existing saved settings keep working.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import StrategyConfig
from app.deps import get_db_session, get_monitor_manager
from app.monitor.manager import MonitorManager
from app.schemas.strategy import StrategyConfigUpdate

router = APIRouter(prefix="/api/strategies", tags=["strategies"])

TRADING_DEFAULTS_KEY = "managed_team_bets"
DEFAULT_CONFIGS: dict[str, dict] = {
    TRADING_DEFAULTS_KEY: {
        "stake": 5.0,
        "stop_loss": 0.20,
        "take_profit": 0.50,
        "poll_seconds": 5.0,
    },
}


def _known(key: str, config: dict) -> dict:
    """Defaults overlaid with saved values, ignoring fields no longer used."""
    defaults = DEFAULT_CONFIGS[key]
    return {**defaults, **{name: value for name, value in config.items() if name in defaults}}


@router.get("")
async def list_strategies(session: AsyncSession = Depends(get_db_session)) -> list[dict]:
    rows = {row.strategy_key: row for row in (await session.scalars(select(StrategyConfig))).all()}
    return [
        {
            "strategy_key": key,
            "config": _known(key, rows[key].config_json if key in rows else {}),
            "updated_at": rows[key].updated_at.isoformat() if key in rows else None,
        }
        for key in DEFAULT_CONFIGS
    ]


@router.put("/{strategy_key}/config")
async def update_strategy_config(
    strategy_key: str,
    body: StrategyConfigUpdate,
    session: AsyncSession = Depends(get_db_session),
    monitor_manager: MonitorManager = Depends(get_monitor_manager),
) -> dict:
    if strategy_key not in DEFAULT_CONFIGS:
        raise HTTPException(status_code=404, detail=f"unknown settings '{strategy_key}'")
    row = await session.scalar(select(StrategyConfig).where(StrategyConfig.strategy_key == strategy_key))
    merged = _known(strategy_key, {**(row.config_json if row else {}), **body.config})
    if row is None:
        row = StrategyConfig(strategy_key=strategy_key, config_json=merged)
        session.add(row)
    else:
        row.config_json = merged
    await session.commit()

    if "poll_seconds" in body.config:
        # Apply immediately; the monitor loop reads this live (see ``PollInterval``).
        try:
            monitor_manager.set_poll_seconds(float(merged["poll_seconds"]))
        except (TypeError, ValueError) as error:
            raise HTTPException(status_code=422, detail=f"invalid poll_seconds: {error}") from error

    return {"strategy_key": strategy_key, "config": row.config_json, "updated_at": row.updated_at.isoformat()}
