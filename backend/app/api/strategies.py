from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.trading_desk_client import TradingDeskClient, TradingDeskError
from app.db.models import RunLog, StrategyConfig
from app.deps import get_db_session, get_monitor_manager, get_trading_desk_client
from app.monitor.manager import MonitorManager
from app.safety import assert_live_confirmed
from app.schemas.strategy import ManagedEnterRequest, ScannerRunRequest, StrategyConfigUpdate
from app.services.managed_positions import enter_positions
from app.services.sports_scanner import BotConfig, SportsBettingBot
from app.services.submission_intents import execute_submission
from app.services.team_signals import find_positions, today_utc

router = APIRouter(prefix="/api/strategies", tags=["strategies"])

DEFAULT_CONFIGS: dict[str, dict] = {
    "sports_scanner": {
        "keyword": "sports",
        "max_bet": 5.0,
        "bankroll_fraction": 0.02,
        "min_edge": 0.05,
        "kelly_fraction": 0.25,
    },
    "managed_team_bets": {
        "stake": 5.0,
        "max_total": 25.0,
        "stop_loss": 0.20,
        "take_profit": 0.50,
        "poll_seconds": 5.0,
    },
}


async def _get_config(session: AsyncSession, key: str) -> dict:
    row = await session.scalar(select(StrategyConfig).where(StrategyConfig.strategy_key == key))
    return row.config_json if row else DEFAULT_CONFIGS[key]


@router.get("")
async def list_strategies(session: AsyncSession = Depends(get_db_session)) -> list[dict]:
    rows = {row.strategy_key: row for row in (await session.scalars(select(StrategyConfig))).all()}
    result = []
    for key, defaults in DEFAULT_CONFIGS.items():
        row = rows.get(key)
        result.append(
            {
                "strategy_key": key,
                "config": row.config_json if row else defaults,
                "updated_at": row.updated_at.isoformat() if row else None,
            }
        )
    return result


@router.put("/{strategy_key}/config")
async def update_strategy_config(
    strategy_key: str,
    body: StrategyConfigUpdate,
    session: AsyncSession = Depends(get_db_session),
    monitor_manager: MonitorManager = Depends(get_monitor_manager),
) -> dict:
    if strategy_key not in DEFAULT_CONFIGS:
        raise HTTPException(status_code=404, detail=f"unknown strategy '{strategy_key}'")
    row = await session.scalar(select(StrategyConfig).where(StrategyConfig.strategy_key == strategy_key))
    merged = {**DEFAULT_CONFIGS[strategy_key], **(row.config_json if row else {}), **body.config}
    if row is None:
        row = StrategyConfig(strategy_key=strategy_key, config_json=merged)
        session.add(row)
    else:
        row.config_json = merged
    await session.commit()

    if strategy_key == "managed_team_bets" and "poll_seconds" in body.config:
        # Apply immediately, not just on the next server restart — the
        # monitor loop reads this live (see ``PollInterval``).
        try:
            monitor_manager.set_poll_seconds(float(merged["poll_seconds"]))
        except (TypeError, ValueError) as error:
            raise HTTPException(status_code=422, detail=f"invalid poll_seconds: {error}") from error

    return {"strategy_key": strategy_key, "config": row.config_json, "updated_at": row.updated_at.isoformat()}


@router.post("/managed_team_bets/scan")
async def managed_team_bets_scan(
    session: AsyncSession = Depends(get_db_session),
    client: TradingDeskClient = Depends(get_trading_desk_client),
) -> list[dict]:
    config = await _get_config(session, "managed_team_bets")
    candidates = await find_positions(client, today_utc(), float(config["stake"]))
    return [asdict(position) for position in candidates]


async def _managed_team_bets_enter(
    body: ManagedEnterRequest,
    session: AsyncSession = Depends(get_db_session),
    client: TradingDeskClient = Depends(get_trading_desk_client),
) -> dict:
    assert_live_confirmed(body.confirm)
    config = await _get_config(session, "managed_team_bets")
    stake = float(config["stake"])
    candidates = await find_positions(client, today_utc(), stake)
    planned_exposure = len(candidates) * stake
    max_total = float(config["max_total"])
    if planned_exposure > max_total:
        raise HTTPException(
            status_code=400,
            detail=f"planned exposure ${planned_exposure:.2f} exceeds configured max ${max_total:.2f}",
        )
    entered = await enter_positions(client, session, candidates, stake)
    session.add(
        RunLog(
            strategy_key="managed_team_bets",
            action="enter",
            payload_json={"stake": stake, "candidate_count": len(candidates)},
            result_json={"entered": [asdict(position) for position in entered]},
            live=True,
        )
    )
    await session.commit()
    return {"entered": [asdict(position) for position in entered]}


async def _sports_scanner_run(
    body: ScannerRunRequest,
    session: AsyncSession = Depends(get_db_session),
    client: TradingDeskClient = Depends(get_trading_desk_client),
) -> dict:
    if body.live:
        assert_live_confirmed(body.confirm)
    config = await _get_config(session, "sports_scanner")
    bot = SportsBettingBot(
        client,
        BotConfig(
            keyword=str(config["keyword"]),
            max_bet=float(config["max_bet"]),
            bankroll_fraction=float(config["bankroll_fraction"]),
            min_edge=float(config["min_edge"]),
            kelly_fraction=float(config["kelly_fraction"]),
            live=body.live,
        ),
    )
    try:
        opportunities = await bot.run(body.probabilities)
    except TradingDeskError as error:
        raise HTTPException(status_code=502, detail=f"scanner run failed: {error.body}") from error
    result = {"opportunities": [asdict(opportunity) for opportunity in opportunities]}
    session.add(
        RunLog(
            strategy_key="sports_scanner",
            action="run",
            payload_json={"probabilities": body.probabilities, "live": body.live},
            result_json=result,
            live=body.live,
        )
    )
    await session.commit()
    return result


@router.post("/managed_team_bets/enter")
async def managed_team_bets_enter(
    body: ManagedEnterRequest,
    session: AsyncSession = Depends(get_db_session),
    client: TradingDeskClient = Depends(get_trading_desk_client),
) -> dict:
    assert_live_confirmed(body.confirm)
    return await execute_submission(
        session,
        client,
        body.request_id,
        "strategy:managed_team_bets",
        body.model_dump(mode="json", exclude={"request_id", "confirm"}),
        lambda guarded: _managed_team_bets_enter(body, session, guarded),
        allow_multiple=True,
    )


@router.post("/sports_scanner/run")
async def sports_scanner_run(
    body: ScannerRunRequest,
    session: AsyncSession = Depends(get_db_session),
    client: TradingDeskClient = Depends(get_trading_desk_client),
) -> dict:
    if not body.live:
        return await _sports_scanner_run(body, session, client)
    assert_live_confirmed(body.confirm)
    return await execute_submission(
        session,
        client,
        body.request_id,
        "strategy:sports_scanner",
        body.model_dump(mode="json", exclude={"request_id", "confirm"}),
        lambda guarded: _sports_scanner_run(body, session, guarded),
        allow_multiple=True,
    )
