"""Signal generation for the ``managed_team_bets`` strategy: which team/market/
side to bet on, decided purely from market data — no order placement, no DB
writes. Mirrors the separation ``sports_scanner.py`` already has between
finding opportunities and acting on them; execution (placing the entry order,
persisting the ``Position`` row, reconciling, exiting) lives in
``managed_positions.py`` and takes this module's ``Position`` as its input.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any

from app.clients.trading_desk_client import TradingDeskClient, TradingDeskError
from app.services import market_parsing
from app.services.team_targets import TEAMS, find_team_token


@dataclass
class Position:
    team: str
    question: str
    token_id: str
    entry_price: float
    shares: float
    condition_id: str = ""
    close_by: datetime | None = None


def today_utc() -> date:
    return datetime.now(timezone.utc).date()


async def find_positions(client: TradingDeskClient, today: date, stake: float) -> list[Position]:
    positions: list[Position] = []
    seen_groups: set[str] = set()
    for team in TEAMS:
        response = await client.list_markets(active=True, keyword=team)
        markets = market_parsing.market_list(response)
        matches: list[tuple[date, str]] = []
        for market in markets:
            token_id = find_team_token(market, team)
            match_date = market_parsing.next_match_date(market)
            group = market_parsing.market_group(market)
            if not token_id or not group or group in seen_groups or match_date is None or match_date < today:
                continue
            matches.append((match_date, group))
        if not matches:
            continue
        match_date, group = min(matches, key=lambda item: item[0])
        sides = [
            market for market in markets
            if market_parsing.market_group(market) == group
            and market_parsing.next_match_date(market) == match_date
            and market_parsing.yes_token(market)
        ]
        priced_sides: list[tuple[float, dict[str, Any], str]] = []
        for market in sides:
            token_id = market_parsing.yes_token(market)
            try:
                estimate = await client.price_estimate(token_id, "buy", stake, "FOK")
                price = market_parsing.number(estimate, "price", "estimated_price", "execution_price")
            except (TradingDeskError, ValueError):
                continue
            priced_sides.append((price, market, token_id))
        if not priced_sides:
            continue
        entry_price, selected, token_id = max(priced_sides, key=lambda item: item[0])
        selected_team = str(selected.get("groupItemTitle") or selected.get("question") or team)
        question = str(selected.get("question") or selected.get("title") or "Unnamed market")
        condition_id = str(selected.get("conditionId") or selected.get("condition_id") or "")
        positions.append(
            Position(
                selected_team,
                f"{match_date.isoformat()} | {question}",
                token_id,
                entry_price,
                0,
                condition_id,
                market_parsing.close_time(selected),
            )
        )
        seen_groups.add(group)
    return positions
