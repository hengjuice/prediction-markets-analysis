"""Single implementation of "resolve a token_id back to a team/outcome label".

Replaces the two near-duplicate implementations that existed in the original
``managed_team_bets.py`` (``recovered_market_label`` and an inline block
inside ``resolved_market_rows``).
"""

from __future__ import annotations

import json
from typing import Any

from app.clients.trading_desk_client import TradingDeskClient, TradingDeskError


async def resolve_market_label(client: TradingDeskClient, condition_id: str, token_id: str) -> tuple[str, str, str]:
    """Return (team_label, question, outcome) for a token, best-effort.

    ``team_label`` is ``"{question} [{outcome}]"`` when the outcome can be
    determined, matching the original scripts' display convention.
    """
    fallback = (f"Token {token_id[:12]}", "Recovered from confirmed trade history", "Yes")
    if not condition_id:
        return fallback
    try:
        market = await client.market_detail(condition_id)
    except TradingDeskError:
        return fallback

    question = str(market.get("question") or market.get("title") or fallback[1])
    outcome = _outcome_for_token(market, token_id)
    team_label = f"{question} [{outcome}]" if outcome else question
    return team_label, question, outcome or "Yes"


def _outcome_for_token(market: dict[str, Any], token_id: str) -> str | None:
    tokens = market.get("tokens")
    if isinstance(tokens, list):
        return next(
            (
                str(token.get("outcome"))
                for token in tokens
                if isinstance(token, dict) and str(token.get("token_id")) == token_id
            ),
            None,
        )
    outcomes = market.get("outcomes")
    token_ids = market.get("clobTokenIds") or market.get("clob_token_ids")
    if isinstance(outcomes, str):
        outcomes = json.loads(outcomes)
    if isinstance(token_ids, str):
        token_ids = json.loads(token_ids)
    return next(
        (str(name) for name, token in zip(outcomes or [], token_ids or [], strict=False) if str(token) == token_id),
        None,
    )
