"""Fixed-team target list and lookup helpers.

Ported from the repo root's ``tomorrows_team_bets.py``.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from app.services import market_parsing

TEAMS = ("Newcastle United", "Real Betis", "Como", "Roma", "Inter")
TEAM_QUESTION_NAMES = {
    "newcastle united": ("newcastle united fc",),
    "real betis": ("real betis balompié", "real betis balompie"),
    "como": ("como 1907",),
    "roma": ("as roma",),
    "inter": ("fc internazionale milano",),
}


def tomorrow_utc() -> date:
    return (datetime.now(timezone.utc) + timedelta(days=1)).date()


def market_date(market: dict[str, Any]) -> date | None:
    for key in ("endDate", "end_date", "closeTime", "close_time", "startDate", "start_date"):
        value = market.get(key)
        if not value:
            continue
        try:
            return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date()
        except ValueError:
            continue
    return None


def is_tomorrow(market: dict[str, Any], target: date) -> bool:
    return market_date(market) == target


def find_team_token(market: dict[str, Any], team: str) -> str | None:
    team_lower = team.casefold()
    for outcome, token_id in market_parsing.outcomes(market):
        if outcome.casefold() == team_lower:
            return token_id
    question = str(market.get("question") or market.get("title") or "").casefold()
    names = TEAM_QUESTION_NAMES.get(team_lower, (team_lower,))
    if any(name in question for name in names) and "win" in question:
        for outcome, token_id in market_parsing.outcomes(market):
            if outcome.casefold() == "yes":
                return token_id
    return None
