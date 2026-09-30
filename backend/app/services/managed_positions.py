"""Persisted, managed position *execution*: enter, exit, recover, reconcile.

Ported from the repo root's ``managed_team_bets.py``. The CLI/argparse/rich
console shell is stripped; state now lives in the SQLAlchemy ``Position``
table (via an ``AsyncSession``) instead of the original raw-sqlite3
``PositionStore``. ``enter_positions``/``recover_positions``/
``reconcile_positions`` are wired up by the Phase 2 background monitor task
and Phase 3 manual-action endpoints; only ``resolved_market_rows`` is called
by a Phase 1 read-only endpoint today.

Signal generation (which team/market/side to bet on) lives separately in
``team_signals.py`` — this module only acts on the ``Position`` candidates it
returns, mirroring the find/act split ``sports_scanner.py`` already has.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.trading_desk_client import TradingDeskClient, TradingDeskError
from app.db.models import Position as PositionRow
from app.services import market_parsing
from app.services.labels import resolve_market_label
from app.services.team_signals import Position

__all__ = ["Position", "conditional_shares", "enter_positions", "manual_exit",
           "recover_positions", "reconcile_positions", "resolved_market_rows",
           "closed_trade_rows"]


async def conditional_shares(
    client: TradingDeskClient, token_id: str, refresh: bool = False
) -> float:
    if refresh:
        await client.balance_sync(asset_type="conditional", token_id=token_id)
    for attempt in range(4):
        result = await client.balance(asset_type="conditional", token_id=token_id)
        shares = market_parsing.number(result, "balance", "available", "amount")
        if shares > 0 or not refresh or attempt == 3:
            return shares
        await asyncio.sleep(1)
        await client.balance_sync(asset_type="conditional", token_id=token_id)
    return 0


async def _upsert_position(
    session: AsyncSession, position: Position, status: str = "OPEN", strategy: str = "managed_team_bets"
) -> None:
    existing = await session.scalar(select(PositionRow).where(PositionRow.token_id == position.token_id))
    if existing:
        existing.team = position.team
        existing.question = position.question
        existing.entry_price = position.entry_price
        existing.shares = position.shares
        existing.status = status
        if position.condition_id:
            existing.condition_id = position.condition_id
        if position.close_by:
            existing.close_by = position.close_by
    else:
        session.add(
            PositionRow(
                token_id=position.token_id,
                condition_id=position.condition_id or None,
                strategy=strategy,
                team=position.team,
                question=position.question,
                entry_price=position.entry_price,
                shares=position.shares,
                status=status,
                close_by=position.close_by,
            )
        )
    await session.commit()


async def enter_positions(
    client: TradingDeskClient,
    session: AsyncSession,
    positions: list[Position],
    stake: float,
    strategy: str = "managed_team_bets",
) -> list[Position]:
    entered: list[Position] = []
    for position in positions:
        try:
            orderbook = await client.orderbook(position.token_id)
            if not orderbook.get("asks"):
                continue
        except TradingDeskError:
            continue
        try:
            previous_shares = await conditional_shares(client, position.token_id)
            await client.place_market_order(
                position.token_id,
                "buy",
                stake,
                order_type="FOK",
                client_order_id=f"managed-{position.token_id}-{int(stake * 100)}",
            )
            after_shares = await conditional_shares(client, position.token_id, refresh=True)
        except (TradingDeskError, ValueError, TypeError):
            continue
        position.shares = after_shares - previous_shares
        if position.shares <= 0:
            continue
        await _upsert_position(session, position, strategy=strategy)
        entered.append(position)
    return entered


async def manual_exit(client: TradingDeskClient, session: AsyncSession, row: PositionRow) -> dict:
    """Sell an open position's full share count at market and mark it closed."""
    exit_price: float | None = None
    try:
        quote = await client.last_trade_price(row.token_id)
        exit_price = market_parsing.number(quote, "price", "last_trade_price", "last_price")
    except (TradingDeskError, ValueError):
        pass

    result = await client.place_market_order(
        row.token_id,
        "sell",
        row.shares,
        order_type="FOK",
        client_order_id=f"manual-exit-{row.token_id}-{int(datetime.now(timezone.utc).timestamp())}",
    )
    row.status = "CLOSED_MANUAL"
    row.closed_at = datetime.now(timezone.utc)
    row.closed_reason = "Manual exit"
    row.exit_price = exit_price
    await session.commit()
    return result


async def recover_positions(client: TradingDeskClient) -> list[Position]:
    history = await client.trade_history()
    trades = history.get("trades", []) if isinstance(history, dict) else []
    cost_by_token: dict[str, float] = {}
    shares_by_token: dict[str, float] = {}
    market_by_token: dict[str, str] = {}
    for trade in trades:
        if not isinstance(trade, dict) or str(trade.get("status", "")).upper() != "CONFIRMED":
            continue
        token_id = str(trade.get("asset_id") or "")
        if not token_id or str(trade.get("side", "")).upper() != "BUY":
            continue
        shares = float(trade.get("size", 0))
        price = float(trade.get("price", 0))
        shares_by_token[token_id] = shares_by_token.get(token_id, 0) + shares
        cost_by_token[token_id] = cost_by_token.get(token_id, 0) + shares * price
        market_by_token[token_id] = str(trade.get("market") or "")

    positions: list[Position] = []
    for token_id, bought_shares in shares_by_token.items():
        try:
            shares = await conditional_shares(client, token_id, refresh=True)
        except TradingDeskError:
            continue
        if shares <= 0.01:
            continue  # dust left over from a sell that didn't fully clear to zero
        market_id = market_by_token.get(token_id, "")
        try:
            detail = await client.market_detail(market_id)
        except TradingDeskError:
            continue
        if detail.get("closed"):
            continue
        entry_price = cost_by_token[token_id] / bought_shares
        team, question, _ = await resolve_market_label(client, market_id, token_id)
        positions.append(
            Position(
                team=team,
                question=question,
                token_id=token_id,
                entry_price=entry_price,
                shares=shares,
                condition_id=market_id,
            )
        )
    return positions


async def reconcile_positions(client: TradingDeskClient, session: AsyncSession) -> list[Position]:
    positions: list[Position] = []
    history = await client.trade_history()
    market_by_token = {
        str(trade.get("asset_id")): str(trade.get("market"))
        for trade in history.get("trades", [])
        if isinstance(trade, dict) and trade.get("asset_id") and trade.get("market")
    }
    open_rows = (
        await session.scalars(select(PositionRow).where(PositionRow.status == "OPEN"))
    ).all()
    for row in open_rows:
        try:
            shares = await conditional_shares(client, row.token_id, refresh=True)
        except TradingDeskError:
            continue
        market_id = market_by_token.get(row.token_id)
        if market_id and not row.condition_id:
            row.condition_id = market_id
        if market_id:
            try:
                detail = await client.market_detail(market_id)
            except TradingDeskError:
                continue
            if detail.get("closed"):
                token_info = next(
                    (
                        token for token in detail.get("tokens", [])
                        if isinstance(token, dict) and str(token.get("token_id")) == row.token_id
                    ),
                    {},
                )
                row.exit_price = 1.0 if token_info.get("winner") else 0.0
                row.status = "CLOSED_RESOLVED"
                row.closed_at = datetime.now(timezone.utc)
                row.closed_reason = "Market resolved"
                await session.commit()
                continue
        if shares <= 0:
            row.status = "CLOSED_RESOLVED"
            row.closed_at = datetime.now(timezone.utc)
            row.closed_reason = "Stale (no shares)"
            await session.commit()
            continue
        if row.question.startswith("Recovered from"):
            team, question, _ = await resolve_market_label(client, market_by_token.get(row.token_id, ""), row.token_id)
            row.team = team
            row.question = question
        row.shares = shares
        await session.commit()
        positions.append(Position(row.team, row.question, row.token_id, row.entry_price, row.shares))
    return positions


async def resolved_market_rows(client: TradingDeskClient) -> list[dict[str, str]]:
    history = await client.trade_history()
    trades = [
        trade for trade in history.get("trades", [])
        if isinstance(trade, dict) and str(trade.get("status", "")).upper() == "CONFIRMED"
    ]
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for trade in trades:
        token = str(trade.get("asset_id") or "")
        market = str(trade.get("market") or "")
        if token and market:
            grouped.setdefault((market, token), []).append(trade)

    rows: list[dict[str, str]] = []
    for (condition_id, token_id), token_trades in grouped.items():
        try:
            detail = await client.market_detail(condition_id)
        except TradingDeskError:
            continue
        if not detail.get("closed"):
            continue
        question = str(detail.get("question") or "Unknown market")
        token_info = next(
            (token for token in detail.get("tokens", [])
             if isinstance(token, dict) and str(token.get("token_id")) == token_id),
            {},
        )
        outcome = str(token_info.get("outcome") or "Unknown")
        buys = sum(float(t.get("size", 0)) for t in token_trades if str(t.get("side")).upper() == "BUY")
        sells = sum(float(t.get("size", 0)) for t in token_trades if str(t.get("side")).upper() == "SELL")
        buy_cost = sum(float(t.get("size", 0)) * float(t.get("price", 0)) for t in token_trades if str(t.get("side")).upper() == "BUY")
        sell_value = sum(float(t.get("size", 0)) * float(t.get("price", 0)) for t in token_trades if str(t.get("side")).upper() == "SELL")
        fees = sum(float(t.get("fee", 0) or 0) for t in token_trades)
        remaining = max(0.0, buys - sells)
        settlement = remaining if token_info.get("winner") else 0.0
        pnl = sell_value + settlement - buy_cost - fees
        result = "WON" if token_info.get("winner") else "LOST"
        rows.append({
            "market": question,
            "outcome": outcome,
            "shares": f"{remaining:.4f}",
            "entry": f"{(buy_cost / buys) if buys else 0:.4f}",
            "result": result,
            "pnl": f"{pnl:+.4f}",
        })
    return rows


_CLOSE_TYPE_LABELS = {
    "CLOSED_STOP": "Stop-loss",
    "CLOSED_TARGET": "Take-profit",
    "CLOSED_MANUAL": "Manual",
    "CLOSED_TIME": "Time exit",
}


def _position_outcome(row: PositionRow) -> str:
    if row.team.endswith("]") and "[" in row.team:
        return row.team.rsplit("[", 1)[1][:-1]
    return "Yes"


def _trade_match_time_iso(trade: dict[str, Any]) -> str | None:
    raw = trade.get("match_time") or trade.get("last_update")
    if raw is None:
        return None
    try:
        return datetime.fromtimestamp(float(raw), tz=timezone.utc).isoformat()
    except (TypeError, ValueError):
        return None


def _split_round_trips(token_trades: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Split one token's trades (chronological) into round-trip cycles.

    Without this, every trade ever made on a market — however many separate
    times you entered and fully exited it — collapses into one aggregate row
    forever, blending entry/exit prices across unrelated trades and making it
    look like history is missing entries. A new cycle starts once the running
    position returns to flat (bought size == sold size) and a later trade on
    the same token arrives; only the *last* cycle can still be open (either
    genuinely open, or awaiting market resolution).
    """
    ordered = sorted(token_trades, key=lambda t: float(t.get("match_time") or 0))
    cycles: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    running = 0.0
    for trade in ordered:
        side = str(trade.get("side", "")).upper()
        size = float(trade.get("size", 0) or 0)
        current.append(trade)
        running += size if side == "BUY" else -size
        if current and abs(running) < 1e-6:
            cycles.append(current)
            current = []
            running = 0.0
    if current:
        cycles.append(current)
    return cycles


async def closed_trade_rows(client: TradingDeskClient, session: AsyncSession) -> list[dict[str, Any]]:
    """Every fully-closed round-trip trade, reconstructed from the Trading
    Desk API's own trade history — not just our local ``Position`` table.

    This matters because a market-resolution close (``resolved_market_rows``'s
    original scope) can always be rebuilt from trade history since the API
    itself knows the market closed. But an *early* exit (stop-loss/take-profit/
    manual, sold while the market was still active) previously showed up only
    if our own DB still had the row — if that row was ever lost (a schema
    migration, disk issue, anything), the trade vanished from history with no
    way back. Here, "sold out fully while the market is still open" is
    detected directly from trade history (sells fully covering buys, on a
    still-active market) — the trade survives even if our DB doesn't.

    Trades on the same token are split into round-trip cycles (see
    ``_split_round_trips``) rather than merged into a single row, so
    re-entering a market you've already exited shows as a distinct trade with
    its own entry/exit/PnL instead of a blended lifetime average.

    The one thing that genuinely only lives in our own DB is *why* an early
    exit happened (stop-loss vs. take-profit vs. manual) — trade history just
    shows a sell, not the reason. Because ``Position.token_id`` is unique,
    our DB only ever remembers the reason for the *current* (most recent)
    cycle on a token — older, already-superseded cycles fall back to the
    generic label "Exited early" with the cycle's own last-fill timestamp.
    """
    reason_by_token: dict[str, tuple[str, str | None]] = {
        row.token_id: (row.closed_reason or "Exited early", row.closed_at.isoformat() if row.closed_at else None)
        for row in (
            await session.scalars(select(PositionRow).where(PositionRow.status != "OPEN"))
        ).all()
    }

    history = await client.trade_history()
    trades = [
        trade for trade in history.get("trades", [])
        if isinstance(trade, dict) and str(trade.get("status", "")).upper() == "CONFIRMED"
    ]
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for trade in trades:
        token = str(trade.get("asset_id") or "")
        market = str(trade.get("market") or "")
        if token and market:
            grouped.setdefault((market, token), []).append(trade)

    rows: list[dict[str, Any]] = []
    for (condition_id, token_id), token_trades in grouped.items():
        cycles = _split_round_trips(token_trades)
        if not cycles:
            continue

        try:
            detail = await client.market_detail(condition_id)
        except TradingDeskError:
            continue
        market_closed = bool(detail.get("closed"))
        question = str(detail.get("question") or "Unknown market")
        token_info = next(
            (token for token in detail.get("tokens", [])
             if isinstance(token, dict) and str(token.get("token_id")) == token_id),
            {},
        )
        outcome = str(token_info.get("outcome") or "Unknown")

        for index, cycle in enumerate(cycles):
            is_last_cycle = index == len(cycles) - 1
            buys = sum(float(t.get("size", 0)) for t in cycle if str(t.get("side")).upper() == "BUY")
            sells = sum(float(t.get("size", 0)) for t in cycle if str(t.get("side")).upper() == "SELL")
            buy_cost = sum(float(t.get("size", 0)) * float(t.get("price", 0)) for t in cycle if str(t.get("side")).upper() == "BUY")
            sell_value = sum(float(t.get("size", 0)) * float(t.get("price", 0)) for t in cycle if str(t.get("side")).upper() == "SELL")
            fees = sum(float(t.get("fee", 0) or 0) for t in cycle)
            remaining = max(0.0, buys - sells)
            # A fully-sold cycle rarely nets to *exactly* zero shares left
            # (minimum tick sizes, balance-sync timing) — tolerate a small
            # leftover as rounding noise rather than "still holding a
            # fraction of a share", which would otherwise explode PnL% by
            # dividing a normal PnL by a near-zero cost basis.
            flat = remaining < max(0.01, buys * 0.01) if buys else True
            still_open = is_last_cycle and not flat

            if still_open and not market_closed:
                continue  # this cycle is the live open position — not closed yet
            entry = (buy_cost / buys) if buys else 0.0

            if still_open:
                # Market resolved while this (last) cycle was still holding.
                settlement = remaining if token_info.get("winner") else 0.0
                pnl = sell_value + settlement - buy_cost - fees
                close_type = "Resolved"
                result = "WON" if token_info.get("winner") else "LOST"
                exit_price = 1.0 if token_info.get("winner") else 0.0
                shares = remaining if remaining > 0 else sells
                closed_at = reason_by_token.get(token_id, (None, None))[1] if is_last_cycle else None
                closed_at = closed_at or _trade_match_time_iso(cycle[-1])
            else:
                pnl = sell_value - buy_cost - fees
                if is_last_cycle:
                    close_type, closed_at = reason_by_token.get(token_id, ("Exited early", None))
                else:
                    close_type, closed_at = "Exited early", None
                closed_at = closed_at or _trade_match_time_iso(cycle[-1])
                result = None
                exit_price = sell_value / sells if sells else 0.0
                shares = sells if sells else remaining

            cost_basis = entry * shares
            pnl_pct = (pnl / cost_basis) if cost_basis else None

            rows.append(
                {
                    "market": question,
                    "outcome": outcome,
                    "shares": shares,
                    "entry": entry,
                    "exit": exit_price,
                    "close_type": close_type,
                    "result": result,
                    "pnl": pnl,
                    "pnl_pct": pnl_pct,
                    "closed_at": closed_at,
                }
            )
    return rows
