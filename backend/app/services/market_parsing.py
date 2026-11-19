"""Shared parsing helpers for the Trading Desk API's market JSON shapes.

Extracted from ``SportsBettingBot``'s static methods and ``managed_team_bets``'s
module-level helpers so both strategies (and the API layer) share one
implementation instead of one importing the other's bot class for statics.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from datetime import UTC, date, datetime
from typing import Any


def market_list(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    for key in ("markets", "data", "items", "results"):
        value = data.get(key) if isinstance(data, dict) else None
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
    return []


def outcomes(market: Mapping[str, Any]) -> list[tuple[str, str]]:
    tokens = market.get("tokens")
    if isinstance(tokens, list):
        results = []
        for token in tokens:
            if not isinstance(token, dict):
                continue
            token_id = token.get("token_id") or token.get("tokenId")
            if token_id:
                results.append((str(token.get("outcome", "unknown")), str(token_id)))
        return results
    ids = market.get("clobTokenIds") or market.get("clob_token_ids") or []
    outcome_names = market.get("outcomes") or [f"outcome-{index}" for index in range(len(ids))]
    if isinstance(ids, str):
        ids = json.loads(ids)
    if isinstance(outcome_names, str):
        outcome_names = json.loads(outcome_names)
    return list(zip(map(str, outcome_names), map(str, ids), strict=False))


def number(data: Any, *keys: str, default: float | None = None) -> float:
    for key in keys:
        value = data.get(key) if isinstance(data, dict) else None
        if value is not None:
            return float(value)
    if default is not None:
        return default
    raise ValueError(f"response did not contain any of {keys}")


def next_match_date(market: dict[str, Any]) -> date | None:
    for key in ("endDate", "end_date", "closeTime", "close_time"):
        value = market.get(key)
        if value:
            try:
                return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date()
            except ValueError:
                continue
    return None


def close_time(market: dict[str, Any]) -> datetime | None:
    """Full close/match timestamp for a market — same source fields as
    ``next_match_date`` but keeping the time-of-day, for time-based exits
    that need to know *when* a match starts, not just what day.
    """
    for key in ("gameStartTime", "endDate", "end_date", "closeTime", "close_time"):
        value = market.get(key)
        if value:
            try:
                parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
                return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
            except ValueError:
                continue
    return None


def market_group(market: dict[str, Any]) -> str:
    slug = str(market.get("slug") or "")
    return slug.rsplit("-", 1)[0] if "-" in slug else slug


def yes_token(market: dict[str, Any]) -> str | None:
    for outcome, token_id in outcomes(market):
        if outcome.casefold() == "yes":
            return token_id
    return None


def token_prices(market: dict[str, Any]) -> dict[str, float]:
    """Map each outcome token_id to its current price, from a ``list_markets``
    (not ``market_detail``) response's parallel ``clobTokenIds``/``outcomePrices``
    arrays. Returns an empty dict if the market has no usable price data.
    """
    ids = market.get("clobTokenIds") or market.get("clob_token_ids") or []
    prices = market.get("outcomePrices") or []
    if isinstance(ids, str):
        ids = json.loads(ids)
    if isinstance(prices, str):
        prices = json.loads(prices)
    result: dict[str, float] = {}
    for token_id, price in zip(ids, prices, strict=False):
        try:
            result[str(token_id)] = float(price)
        except (TypeError, ValueError):
            continue
    return result


_TEAM_QUESTION_RE = re.compile(r"Will (.+?) win(?: on| the|\?)", re.IGNORECASE)


def extract_search_keyword(question: str) -> str | None:
    """Best-effort team/subject name pulled out of a "Will X win...?" style
    question, for use as a display label (see ``market_browser._group_title``).
    Mirrors the display-label regex from the original ``managed_team_bets.py``
    CLI. Returns ``None`` — deliberately, no fallback — when the question
    isn't in that shape, since callers use this for a clean short name, not
    a search key; see ``market_search_keyword`` for the latter.
    """
    match = _TEAM_QUESTION_RE.search(question)
    return match.group(1).strip() if match else None


def market_search_keyword(question: str) -> str | None:
    """Best-effort ``list_markets`` keyword for re-locating this question's
    market — used to enrich a known token with live price/volume/liquidity/
    etc. (see ``market_metadata.fetch_price_and_metadata``).

    A ``managed_team_bets`` position's stored question is prefixed with a
    match date ("2026-09-16 | Will X win...?" — see ``team_signals.
    find_positions``) that doesn't literally appear in the market's own
    question text server-side, so those need ``extract_search_keyword``'s
    team-name regex to strip it down to something that will actually match.
    Everything else (markets opened via the browser, or non-"Will X win"
    phrasings like "Team A vs. Team B" or a policy question) has its
    market's own question stored verbatim, and the Trading Desk API's
    ``keyword`` is a literal substring match against that same field — so
    the raw question text matches on its own. Without this fallback,
    ``list_markets`` was never even called for these, so Open Orders/Open
    Positions rows for anything other than the sports-bet phrasing had no
    volume/liquidity/bid-ask/etc.
    """
    return extract_search_keyword(question) or (question.strip() or None)
