"""Enter and manage the five selected team positions.

The default is a preview. A live run requires both ``--live`` and
``SPORTS_BOT_LIVE=1``. The stop and take-profit thresholds are price-based,
not a full Bollinger-band calculation.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any

from dotenv import load_dotenv
from loguru import logger
from rich.console import Console
from rich.console import Group
from rich.live import Live
from rich.table import Table

from sports_betting_bot import SportsBettingBot
from tomorrows_team_bets import TEAMS, find_team_token
from trading_desk_client import TradingDeskClient, TradingDeskError

load_dotenv()

CONSOLE = Console()


class CompatibleLogger:
    @staticmethod
    def _format(message: str, args: tuple[Any, ...]) -> str:
        return message % args if args else message

    def info(self, message: str, *args: Any) -> None:
        logger.info(self._format(message, args))

    def warning(self, message: str, *args: Any) -> None:
        logger.warning(self._format(message, args))

    def error(self, message: str, *args: Any) -> None:
        logger.error(self._format(message, args))


LOGGER = CompatibleLogger()


def rich_log_sink(message) -> None:
    record = message.record
    level = record["level"].name
    color = {"DEBUG": "dim", "INFO": "cyan", "WARNING": "yellow", "ERROR": "red"}.get(
        level, "white"
    )
    timestamp = record["time"].strftime("%H:%M:%S")
    text = record["message"]
    CONSOLE.print(f"[dim]{timestamp}[/] [{color}]{level:<7}[/] {text}", markup=False)


def monitor_table(updated: str, rows: list[dict[str, str]], account: str = "") -> Table:
    title = f"Sports Trading Monitor | {updated}"
    if account:
        title += f" | {account}"
    table = Table(title=title, expand=True)
    table.add_column("Market", overflow="fold")
    table.add_column("Size", justify="right")
    table.add_column("Outcome")
    table.add_column("Entry", justify="right")
    table.add_column("Current", justify="right")
    table.add_column("PnL", justify="right")
    table.add_column("PnL %", justify="right")
    table.add_column("Status")
    for row in rows:
        pnl_style = "green" if row["pnl"].startswith("+") else "red" if row["pnl"].startswith("-") else "white"
        pnl_pct_style = "green" if row["pnl_pct"].startswith("+") else "red" if row["pnl_pct"].startswith("-") else "white"
        status_style = "green" if row["status"] in ("Open", "Take-profit") else "red" if "Stop" in row["status"] else "yellow"
        table.add_row(
            row["market"], row["size"], row["outcome"], row["entry"], row["current"],
            f"[{pnl_style}]{row['pnl']}[/]",
            f"[{pnl_pct_style}]{row['pnl_pct']}[/]",
            f"[{status_style}]{row['status']}[/]",
        )
    table.show_lines = True
    table.border_style = "dim"
    return table


def position_display(position: Position) -> str:
    """Show shares together with the team and outcome held."""
    outcome = "Yes"
    label = position.team
    if label.endswith("]") and "[" in label:
        label, outcome = label.rsplit("[", 1)
        label = label.rstrip()
        outcome = outcome[:-1]
    match = re.search(r"Will (.+?) win(?: on| the|\?)", position.question)
    if match:
        label = match.group(1)
    return f"{position.shares:.4f} {label} ({outcome})"


def position_outcome(position: Position) -> str:
    if position.team.endswith("]") and "[" in position.team:
        return position.team.rsplit("[", 1)[1][:-1]
    return "Yes"


def resolved_table(rows: list[dict[str, str]]) -> Table:
    table = Table(title="Resolved Markets", expand=True, show_lines=True, border_style="dim")
    for column in ("Market", "Outcome", "Shares", "Entry", "Result", "PnL"):
        table.add_column(column, justify="right" if column not in ("Market", "Outcome", "Result") else "left")
    for row in rows:
        pnl = row["pnl"]
        style = "green" if pnl.startswith("+") else "red" if pnl.startswith("-") else "white"
        table.add_row(
            row["market"], row["outcome"], row["shares"], row["entry"],
            row["result"], f"[{style}]{pnl}[/]",
        )
    return table


async def account_summary(client: TradingDeskClient) -> str:
    try:
        balance = await client.balance(asset_type="collateral")
        amount = balance.get("balance", "unknown")
        allowances = balance.get("allowances", {})
        enabled = sum(bool(value) for value in allowances.values()) if isinstance(allowances, dict) else 0
        total = len(allowances) if isinstance(allowances, dict) else 0
        return f"Balance ${float(amount):.4f} | Allowances {enabled}/{total} enabled"
    except (TradingDeskError, ValueError, TypeError) as error:
        LOGGER.warning("balance/allowance lookup failed: %s", error)
        return "Balance unavailable | Allowances unavailable"


def log_api_problem(action: str, position: str, error: TradingDeskError) -> None:
    detail = error.body.get("detail") if isinstance(error.body, dict) else error.body
    if error.status_code == 422 and "No orderbook exists" in str(detail):
        LOGGER.warning("%s for %s skipped: token has no active order book", action, position)
    else:
        LOGGER.warning("%s for %s failed (%s): %s", action, position, error.status_code, detail)


@dataclass
class Position:
    team: str
    question: str
    token_id: str
    entry_price: float
    shares: float


class PositionStore:
    def __init__(self, path: str):
        self.connection = sqlite3.connect(path)
        self.connection.execute(
            """CREATE TABLE IF NOT EXISTS positions (
                token_id TEXT PRIMARY KEY,
                team TEXT NOT NULL,
                question TEXT NOT NULL,
                entry_price REAL NOT NULL,
                shares REAL NOT NULL,
                status TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        self.connection.commit()

    def save(self, position: Position, status: str = "OPEN") -> None:
        self.connection.execute(
            """INSERT INTO positions
               (token_id, team, question, entry_price, shares, status)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(token_id) DO UPDATE SET
                 team=excluded.team, question=excluded.question,
                 entry_price=excluded.entry_price, shares=excluded.shares,
                 status=excluded.status, updated_at=CURRENT_TIMESTAMP""",
            (position.token_id, position.team, position.question,
             position.entry_price, position.shares, status),
        )
        self.connection.commit()

    def open_positions(self) -> list[Position]:
        rows = self.connection.execute(
            "SELECT team, question, token_id, entry_price, shares "
            "FROM positions WHERE status = 'OPEN'"
        ).fetchall()
        return [Position(*row) for row in rows]

    def close(self, token_id: str) -> None:
        self.connection.execute(
            "UPDATE positions SET status = 'CLOSED', updated_at=CURRENT_TIMESTAMP "
            "WHERE token_id = ?", (token_id,)
        )
        self.connection.commit()

    def close_connection(self) -> None:
        self.connection.close()


def today_utc() -> date:
    return datetime.now(timezone.utc).date()


def response_number(data: Any, *keys: str) -> float:
    return SportsBettingBot._number(data, *keys)


def market_group(market: dict[str, Any]) -> str:
    slug = str(market.get("slug") or "")
    return slug.rsplit("-", 1)[0] if "-" in slug else slug


def market_yes_token(market: dict[str, Any]) -> str | None:
    for outcome, token_id in SportsBettingBot._outcomes(market):
        if outcome.casefold() == "yes":
            return token_id
    return None


async def find_positions(client: TradingDeskClient, today: date, stake: float) -> list[Position]:
    positions: list[Position] = []
    seen_groups: set[str] = set()
    for team in TEAMS:
        response = await client.list_markets(active=True, keyword=team)
        markets = SportsBettingBot._market_list(response)
        matches: list[tuple[date, str]] = []
        for market in SportsBettingBot._market_list(response):
            token_id = find_team_token(market, team)
            match_date = next_match_date(market)
            group = market_group(market)
            if not token_id or not group or group in seen_groups or match_date is None or match_date < today:
                continue
            matches.append((match_date, group))
        if not matches:
            print(f"{team}: no future win market found; skipping")
            continue
        match_date, group = min(matches, key=lambda item: item[0])
        sides = [
            market for market in markets
            if market_group(market) == group and next_match_date(market) == match_date
            and market_yes_token(market)
        ]
        priced_sides: list[tuple[float, dict[str, Any], str]] = []
        for market in sides:
            token_id = market_yes_token(market)
            try:
                estimate = await client.price_estimate(token_id, "buy", stake, "FOK")
                price = response_number(estimate, "price", "estimated_price", "execution_price")
            except (TradingDeskError, ValueError):
                continue
            priced_sides.append((price, market, token_id))
        if not priced_sides:
            print(f"{team}: no executable sides found for {match_date.isoformat()}; skipping")
            continue
        entry_price, selected, token_id = max(priced_sides, key=lambda item: item[0])
        selected_team = str(selected.get("groupItemTitle") or selected.get("question") or team)
        question = str(selected.get("question") or selected.get("title") or "Unnamed market")
        positions.append(Position(selected_team, f"{match_date.isoformat()} | {question}", token_id, entry_price, 0))
        seen_groups.add(group)
    return positions


def next_match_date(market: dict[str, Any]) -> date | None:
    for key in ("endDate", "end_date", "closeTime", "close_time"):
        value = market.get(key)
        if value:
            try:
                return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date()
            except ValueError:
                continue
    return None


async def enter_positions(
    client: TradingDeskClient, positions: list[Position], stake: float,
    store: PositionStore,
) -> list[Position]:
    entered: list[Position] = []
    for position in positions:
        try:
            orderbook = await client.orderbook(position.token_id)
            if not orderbook.get("asks"):
                LOGGER.warning("skipping %s: no active asks", position.team)
                continue
        except TradingDeskError as error:
            LOGGER.warning("skipping %s: order book unavailable: %s", position.team, error)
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
        except TradingDeskError as error:
            log_api_problem("entry", position.team, error)
            continue
        except (ValueError, TypeError) as error:
            LOGGER.warning("entry for %s returned invalid data: %s", position.team, error)
            continue
        position.shares = after_shares - previous_shares
        if position.shares <= 0:
            LOGGER.warning("skipping %s: entry did not produce a visible fill", position.team)
            continue
        store.save(position)
        LOGGER.info("entered %s: %.6f shares at %.4f", position.team, position.shares, position.entry_price)
        entered.append(position)
    return entered


async def conditional_shares(
    client: TradingDeskClient, token_id: str, refresh: bool = False
) -> float:
    if refresh:
        await client.balance_sync(asset_type="conditional", token_id=token_id)
    for attempt in range(4):
        result = await client.balance(asset_type="conditional", token_id=token_id)
        shares = response_number(result, "balance", "available", "amount")
        if shares > 0 or not refresh or attempt == 3:
            return shares
        await asyncio.sleep(1)
        await client.balance_sync(asset_type="conditional", token_id=token_id)
    return 0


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
        except TradingDeskError as error:
            log_api_problem("recovery", token_id[:12], error)
            continue
        if shares <= 0:
            continue
        market_id = market_by_token.get(token_id, "")
        try:
            detail = await client.market_detail(market_id)
        except TradingDeskError as error:
            log_api_problem("market status", token_id[:12], error)
            continue
        if detail.get("closed"):
            continue
        entry_price = cost_by_token[token_id] / bought_shares
        team, question = await recovered_market_label(
            client, market_id, token_id
        )
        positions.append(
            Position(
                team=team,
                question=question,
                token_id=token_id,
                entry_price=entry_price,
                shares=shares,
            )
        )
    return positions


async def recovered_market_label(
    client: TradingDeskClient, condition_id: str, token_id: str
) -> tuple[str, str]:
    fallback = (f"Token {token_id[:12]}", "Recovered from confirmed trade history")
    if not condition_id:
        return fallback
    try:
        market = await client.market_detail(condition_id)
    except TradingDeskError as error:
        LOGGER.warning("market label lookup failed for %s: %s", token_id[:12], error)
        return fallback
    question = str(market.get("question") or market.get("title") or fallback[1])
    detail_tokens = market.get("tokens")
    if isinstance(detail_tokens, list):
        outcome = next(
            (
                str(token.get("outcome"))
                for token in detail_tokens
                if isinstance(token, dict) and str(token.get("token_id")) == token_id
            ),
            "Yes",
        )
        return f"{question} [{outcome}]", question
    outcomes = market.get("outcomes")
    tokens = market.get("clobTokenIds") or market.get("clob_token_ids")
    if isinstance(outcomes, str):
        outcomes = json.loads(outcomes)
    if isinstance(tokens, str):
        tokens = json.loads(tokens)
    outcome = next(
        (str(name) for name, token in zip(outcomes or [], tokens or []) if str(token) == token_id),
        "Yes",
    )
    return f"{question} [{outcome}]", question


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
        except TradingDeskError as error:
            LOGGER.warning("resolved market lookup failed for %s: %s", token_id[:12], error)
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


async def reconcile_positions(
    client: TradingDeskClient, store: PositionStore
) -> list[Position]:
    positions: list[Position] = []
    trades = await client.trade_history()
    market_by_token = {
        str(trade.get("asset_id")): str(trade.get("market"))
        for trade in trades.get("trades", [])
        if isinstance(trade, dict) and trade.get("asset_id") and trade.get("market")
    }
    for position in store.open_positions():
        try:
            shares = await conditional_shares(client, position.token_id, refresh=True)
        except TradingDeskError as error:
            log_api_problem("reconciliation", position.team, error)
            continue
        market_id = market_by_token.get(position.token_id)
        if market_id:
            try:
                detail = await client.market_detail(market_id)
            except TradingDeskError as error:
                log_api_problem("market status", position.team, error)
                continue
            if detail.get("closed"):
                store.close(position.token_id)
                LOGGER.info("moved resolved market out of active positions: %s", position.team)
                continue
        if shares <= 0:
            store.close(position.token_id)
            LOGGER.info("closed stale position record for %s", position.team)
            continue
        if position.team.startswith("Recovered ") or position.question.startswith("Recovered from"):
            team, question = await recovered_market_label(
                client, market_by_token.get(position.token_id, ""), position.token_id
            )
            position.team = team
            position.question = question
        position.shares = shares
        store.save(position)
        positions.append(position)
    return positions


async def monitor_positions(
    client: TradingDeskClient,
    positions: list[Position],
    stop_loss: float,
    take_profit: float,
    poll_seconds: float,
    max_cycles: int,
    store: PositionStore | None = None,
    resolved_rows: list[dict[str, str]] | None = None,
) -> None:
    remaining = list(positions)
    cycle = 0
    rows: dict[str, dict[str, str]] = {
        position.token_id: {
            "market": position.team if position.question.startswith("Recovered from") else position.question,
            "size": f"{position.shares:.4f} shares",
            "outcome": position_outcome(position),
            "entry": f"{position.entry_price:.4f}",
            "current": "--",
            "pnl": "--",
            "pnl_pct": "--",
            "status": "Waiting",
        }
        for position in remaining
    }
    account = await account_summary(client)
    def frame(updated: str):
        parts = [monitor_table(updated, list(rows.values()), account)]
        if resolved_rows:
            parts.append(resolved_table(resolved_rows))
        return Group(*parts)

    with Live(frame("starting"), console=CONSOLE, refresh_per_second=4) as live:
        while remaining and (max_cycles == 0 or cycle < max_cycles):
            cycle += 1
            for position in remaining[:]:
                row = rows[position.token_id]
                try:
                    quote = await client.last_trade_price(position.token_id)
                    current = response_number(quote, "price", "last_trade_price", "last_price")
                except (TradingDeskError, ValueError) as error:
                    row["status"] = "Price unavailable"
                    log_api_problem("price read", row["market"], error) if isinstance(error, TradingDeskError) else LOGGER.warning(
                        "price read for %s returned invalid data: %s", row["market"], error
                    )
                    continue
                change = current / position.entry_price - 1
                pnl = (current - position.entry_price) * position.shares
                profit_target = min(take_profit, (1 / position.entry_price) - 1)
                row.update(
                    current=f"{current:.4f}",
                    pnl=f"{pnl:+.4f}",
                    pnl_pct=f"{change:+.2%}",
                    status="Open",
                )
                if change <= -stop_loss or change >= profit_target:
                    try:
                        await client.place_market_order(
                            position.token_id,
                            "sell",
                            position.shares,
                            order_type="FOK",
                            client_order_id=f"exit-{position.token_id}-{cycle}",
                        )
                    except TradingDeskError as error:
                        row["status"] = "Exit retry"
                        log_api_problem("exit", row["market"], error)
                        continue
                    reason = "Stop-loss" if change <= -stop_loss else "Take-profit"
                    LOGGER.info("closed %s by %s at %.4f", row["market"], reason, current)
                    if store is not None:
                        store.close(position.token_id)
                    row["status"] = reason
                    remaining.remove(position)
            account = await account_summary(client)
            live.update(frame(datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
            if remaining:
                await asyncio.sleep(poll_seconds)


async def run(args: argparse.Namespace) -> None:
    if args.live and os.environ.get("LIVE_TRADING") != "1":
        raise RuntimeError("live trading requires LIVE_TRADING=1 in .env")
    logger.remove()
    logger.add(rich_log_sink, level=args.log_level)
    logger.add(
        args.log_file,
        level=args.log_level,
        format="{time:YYYY-MM-DD HH:mm:ss.SSS} | {level:<7} | {message}",
        encoding="utf-8",
    )
    today = today_utc()
    store = PositionStore(args.db)
    async with TradingDeskClient(
        os.environ["BASE_URL"],
        email=os.environ.get("USER_EMAIL"),
        password=os.environ.get("USER_PASSWORD"),
    ) as client:
        await client.login()
        resume_mode = args.resume or (args.live and not args.enter)
        if resume_mode:
            positions = await reconcile_positions(client, store)
            if not positions:
                positions = await recover_positions(client)
                for position in positions:
                    store.save(position)
            if positions:
                print(f"Recovered {len(positions)} existing position(s); no new entries will be placed.")
            else:
                print("No existing positions found to resume.")
                return
        else:
            positions = await find_positions(client, today, args.stake)
            fresh_positions = positions
            if args.live:
                existing = await recover_positions(client)
                existing_tokens = {position.token_id for position in existing}
                fresh_positions = [
                    position for position in positions if position.token_id not in existing_tokens
                ]
                positions = existing + fresh_positions
                if existing:
                    for position in existing:
                        store.save(position)
                    print(f"Keeping {len(existing)} existing position(s); skipping duplicate entries.")
        if not positions:
            print("No unambiguous positions found.")
            return
        resolved_rows = await resolved_market_rows(client)
        planned_exposure = sum(
            position.shares * position.entry_price
            if resume_mode or (args.live and position not in fresh_positions)
            else args.stake
            for position in positions
        )
        if planned_exposure > args.max_total and not args.ignore_max_total:
            raise RuntimeError(
                f"planned exposure ${planned_exposure:.2f} exceeds "
                f"--max-total ${args.max_total:.2f}"
            )
        if planned_exposure > args.max_total and args.ignore_max_total:
            LOGGER.warning(
                "ignoring exposure cap: planned $%.2f exceeds configured max $%.2f",
                planned_exposure,
                args.max_total,
            )
        if resume_mode:
            print(f"Managing recovered positions as of {today.isoformat()} (UTC)")
        else:
            print(f"Selecting each team\'s next match from {today.isoformat()} (UTC)")
        if not args.live:
            account = await account_summary(client)
            preview_rows = [
                {
                    "market": position.team if position.question.startswith("Recovered from") else position.question,
                    "size": f"{position.shares:.4f} shares",
                    "outcome": position_outcome(position),
                    "entry": f"{position.entry_price:.4f}",
                    "current": "--",
                    "pnl": "--",
                    "pnl_pct": "--",
                    "status": (
                        f"stop {position.entry_price * (1 - args.stop_loss):.4f} / "
                        f"target {min(1.0, position.entry_price * (1 + args.take_profit)):.4f}"
                    ),
                }
                for position in positions
            ]
            CONSOLE.print(monitor_table("preview", preview_rows, account))
            if resolved_rows:
                CONSOLE.print(resolved_table(resolved_rows))
            print("Dry run only: no orders were placed or monitored.")
            return
        if not resume_mode and args.live:
            entered = await enter_positions(client, fresh_positions, args.stake, store)
            positions = [position for position in positions if position not in fresh_positions]
            positions.extend(entered)
            if not positions:
                LOGGER.warning("no positions were entered or recovered; nothing to monitor")
                return
        await monitor_positions(
            client,
            positions,
            args.stop_loss,
            args.take_profit,
            args.poll_seconds,
            args.max_cycles,
            store,
            resolved_rows,
        )
    store.close_connection()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stake", type=float, default=5.0, help="pUSD per team")
    parser.add_argument("--max-total", type=float, default=25.0, help="maximum total pUSD")
    parser.add_argument(
        "--ignore-max-total",
        action="store_true",
        help="bypass the portfolio exposure cap",
    )
    parser.add_argument("--stop-loss", type=float, default=0.20, help="fractional loss exit")
    parser.add_argument("--take-profit", type=float, default=0.50, help="fractional profit exit")
    parser.add_argument("--poll-seconds", type=float, default=30.0)
    parser.add_argument("--max-cycles", type=int, default=0, help="0 means monitor indefinitely")
    parser.add_argument("--live", action="store_true", help="place and manage live orders")
    parser.add_argument("--db", default="managed_positions.sqlite3", help="SQLite state file")
    parser.add_argument(
        "--log-level", default="INFO", choices=("DEBUG", "INFO", "WARNING", "ERROR")
    )
    parser.add_argument("--log-file", default="managed_monitor.log")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--resume", action="store_true", help="recover existing positions only")
    mode.add_argument("--enter", action="store_true", help="enter new positions")
    args = parser.parse_args()
    if args.stake <= 0 or args.max_total <= 0 or args.poll_seconds <= 0:
        parser.error("stake, max-total, and poll-seconds must be positive")
    if not 0 < args.stop_loss < 1 or args.take_profit <= 0 or args.max_cycles < 0:
        parser.error("invalid stop-loss, take-profit, or max-cycles")
    return args


if __name__ == "__main__":
    asyncio.run(run(parse_args()))
