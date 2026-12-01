"""Browse active markets for the "open a position" UI flow.

Read-only: no DB writes, no safety gate needed (browsing places no orders).
Reuses the same parsing/enrichment already built for the positions table.

Markets that share a ``market_group`` slug prefix (e.g. "Win Team A" /
"Win Team B" / "Draw" for the same match, exactly what ``find_positions``
already groups via the same helper) are combined into one display row with
one outcome pill per side, instead of one row per side each with its own
redundant Yes/No pills — matching how these grouped ("negRisk") markets are
actually meant to be traded.
"""

from __future__ import annotations

from typing import Any

from app.clients.trading_desk_client import TradingDeskClient
from app.services import market_parsing
from app.services.market_categories import categorize
from app.services.market_metadata import extract_metadata


def _group_title(members: list[dict[str, Any]]) -> str:
    names: list[str] = []
    for member in members:
        name = market_parsing.extract_search_keyword(str(member.get("question") or ""))
        if name and name not in names:
            names.append(name)
    if len(names) >= 2:
        return " vs ".join(names[:2])
    if names:
        return names[0]
    return str(members[0].get("question") or "Match")


def _outcome_from_market(market: dict[str, Any], label: str | None = None) -> dict[str, Any] | None:
    token_id = market_parsing.yes_token(market)
    if not token_id:
        return None
    prices = market_parsing.token_prices(market)
    return {
        "token_id": token_id,
        "outcome": label or "Yes",
        "price": prices.get(token_id),
        "condition_id": str(market.get("conditionId") or market.get("condition_id") or ""),
        "question": str(market.get("question") or market.get("title") or "Unnamed market"),
    }


MAX_FETCH_LIMIT = 100
"""``GET /v1/markets`` has no pagination (no cursor/offset, unlike
``/v1/trades``) and hard-caps at 100 results per call regardless of the
``limit`` requested (confirmed empirically: 100 through 500 all return
exactly 100). We can never see more than this in one screen — there is no
way to page further through this endpoint."""


async def browse_markets(
    client: TradingDeskClient, keyword: str = "", limit: int = 60, category: str | None = None
) -> list[dict]:
    """``keyword`` is a literal substring match against the Trading Desk API's
    market question text (not a category tag) — an empty keyword browses all
    active markets unfiltered rather than searching for the literal word.

    ``category`` filters the results by ``market_categories.categorize``
    (best-effort — see that module's docstring). There's no server-side
    category filter, so filtering narrows client-side from the same
    ``MAX_FETCH_LIMIT``-sized pool every other browse already fetches.

    Always fetches at ``MAX_FETCH_LIMIT`` — the endpoint's real ceiling —
    regardless of ``limit`` or whether a keyword/category is given, since a
    single call there costs the same either way and a smaller ``limit`` only
    trims the *display* count afterward.
    """
    response = await client.list_markets(active=True, keyword=keyword or None, limit=MAX_FETCH_LIMIT)
    markets = market_parsing.market_list(response)

    groups: dict[str, list[dict[str, Any]]] = {}
    for market in markets:
        group = market_parsing.market_group(market)
        key = group or str(market.get("conditionId") or market.get("question") or id(market))
        groups.setdefault(key, []).append(market)

    results: list[dict] = []
    for members in groups.values():
        if len(members) > 1:
            outcomes = []
            for member in members:
                label = str(member.get("groupItemTitle") or "").strip() or None
                outcome = _outcome_from_market(member, label)
                if outcome:
                    outcomes.append(outcome)
            if not outcomes:
                continue
            representative = members[0]
            results.append(
                {
                    "condition_id": "",
                    "question": _group_title(members),
                    "outcomes": outcomes,
                    "category": categorize(representative),
                    **extract_metadata(representative),
                }
            )
        else:
            market = members[0]
            prices = market_parsing.token_prices(market)
            condition_id = str(market.get("conditionId") or market.get("condition_id") or "")
            question = str(market.get("question") or market.get("title") or "Unnamed market")
            outcomes = [
                {
                    "token_id": token_id,
                    "outcome": name,
                    "price": prices.get(token_id),
                    "condition_id": condition_id,
                    "question": question,
                }
                for name, token_id in market_parsing.outcomes(market)
            ]
            results.append(
                {
                    "condition_id": condition_id,
                    "question": question,
                    "outcomes": outcomes,
                    "category": categorize(market),
                    **extract_metadata(market),
                }
            )

    if category:
        results = [row for row in results if row["category"] == category]
    return results[:limit]
