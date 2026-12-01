"""Best-effort top-level category classification for a market.

The Trading Desk API's ``/v1/markets`` passthrough carries no clean
"category" field — Polymarket's own tag data isn't included in the response
(``tags`` always comes back ``null`` here). The closest real signal is a
market's ``events[].series`` (e.g. "FOMC", "Primera A", "WTA"), which only
exists for recurring/series markets. Everything else has no structured
signal at all, so this classifies from keywords in the series title/slug and
the question/slug text — the same rough buckets Polymarket's own site tabs
use. It's necessarily approximate: treat it as a browsing aid, not ground
truth.
"""

from __future__ import annotations

from typing import Any

CATEGORIES = ["Politics", "Sports", "Crypto", "Business", "Science", "Culture", "World", "Other"]

# Slugs (or slug substrings) Polymarket uses for its sports leagues/series —
# an unambiguous signal when present, checked before any keyword guessing.
_SPORTS_SERIES_HINTS = (
    "nba",
    "nfl",
    "nhl",
    "mlb",
    "epl",
    "premier-league",
    "la-liga",
    "laliga",
    "bundesliga",
    "serie-a",
    "ligue-1",
    "ucl",
    "uefa",
    "champions-league",
    "primera-a",
    "mls",
    "wta",
    "atp",
    "league-of-legends",
    "csgo",
    "cs2",
    "valorant",
    "dota",
    "esports",
    "ufc",
    "boxing",
    "formula-1",
    "-f1",
    "golf",
    "tennis",
    "cricket",
    "rugby",
    "nrl",
    "afl",
)

# Checked in order — a category earlier in this dict wins on a tie, which
# matters for phrases like "win the ... nomination" that would otherwise
# also trip the generic Sports fallback below.
_KEYWORDS: dict[str, tuple[str, ...]] = {
    "Politics": (
        "president",
        "election",
        "senate",
        "congress",
        "governor",
        "prime minister",
        "parliament",
        "impeach",
        "referendum",
        " vote ",
        "republican",
        "democrat",
        "fomc",
        " fed ",
        "federal reserve",
        "interest rate",
        "nomination",
        "cabinet",
        "supreme court",
        "legislation",
        "signed into law",
        "shutdown",
        "mayor",
    ),
    "Crypto": (
        "bitcoin",
        "btc",
        "ethereum",
        " eth ",
        "solana",
        "crypto",
        "blockchain",
        "token",
        "defi",
        "nft",
        "stablecoin",
        "altcoin",
    ),
    "Business": (
        "stock",
        "s&p",
        "nasdaq",
        "dow jones",
        "ipo",
        "earnings",
        "recession",
        "gdp",
        "inflation",
        "unemployment",
        "layoffs",
        "acquisition",
        "merger",
        "bankrupt",
        " ceo ",
        "revenue",
        "tariff",
    ),
    "Science": (
        "nasa",
        "spacex",
        "climate",
        "vaccine",
        "ai model",
        "artificial intelligence",
        "openai",
        "asteroid",
        "hurricane",
        "earthquake",
        "alien",
        "ufo",
    ),
    "Culture": (
        "oscar",
        "grammy",
        "box office",
        "album",
        "movie",
        "netflix",
        "celebrity",
        "award",
        "emmy",
        "billboard",
    ),
    "World": (
        "war",
        "ceasefire",
        "invad",
        "sanctions",
        "united nations",
        "nato",
        "treaty",
        "coup",
        "regime",
    ),
}

_SPORTS_KEYWORDS = ("win on", "win the", " vs.", " vs ", "championship", "playoff", "tournament")


def categorize(market: dict[str, Any]) -> str:
    haystacks: list[str] = [str(market.get("question") or ""), str(market.get("slug") or "")]

    for event in market.get("events") or []:
        if not isinstance(event, dict):
            continue
        for series in event.get("series") or []:
            if not isinstance(series, dict):
                continue
            slug = str(series.get("slug") or "").lower()
            if any(hint in slug for hint in _SPORTS_SERIES_HINTS):
                return "Sports"
            haystacks.append(str(series.get("title") or ""))
            haystacks.append(slug)

    text = f" {' '.join(haystacks).lower()} "

    for category, keywords in _KEYWORDS.items():
        if any(keyword in text for keyword in keywords):
            return category

    if any(keyword in text for keyword in _SPORTS_KEYWORDS):
        return "Sports"

    return "Other"
