"""Public Gamma discovery. No Trading Desk credentials or trading methods."""

import asyncio
import json
import math
import re
import time
from collections import OrderedDict
from datetime import UTC, datetime

import httpx

CATEGORIES = [
    {"slug": slug, "label": label}
    for slug, label in [
        ("politics", "Politics"),
        ("sports", "Sports"),
        ("crypto", "Crypto"),
        ("finance", "Finance"),
        ("economics", "Economics"),
        ("tech", "Tech"),
        ("pop-culture", "Culture"),
        ("world", "World"),
        ("science", "Science"),
    ]
]
SORTS = {
    "trending": ("volume24hr", False),
    "volume": ("volume", False),
    "newest": ("createdAt", False),
    "ending": ("endDate", True),
}


def array(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (ValueError, TypeError):
            return []
    return value if isinstance(value, list) else []


def number(value):
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (ValueError, TypeError):
        return None


def image_url(value):
    return value if isinstance(value, str) and value.startswith("https://") else None


def normalize_market(raw):
    if (
        not isinstance(raw, dict)
        or raw.get("closed") is True
        or raw.get("archived") is True
        or raw.get("active") is False
    ):
        return None
    condition = str(raw.get("conditionId") or "")
    names, ids, prices = array(raw.get("outcomes")), array(raw.get("clobTokenIds")), array(raw.get("outcomePrices"))
    compatible = (
        str(raw.get("version") or "v1").lower() not in {"v2", "2"}
        and bool(condition)
        and len(ids) == len(names)
        and len(names) >= 2
        and all(re.fullmatch(r"\d{1,100}", str(t)) for t in ids)
    )
    tradable = compatible and raw.get("acceptingOrders") is True and raw.get("enableOrderBook") is True
    outcomes = []
    for index, name in enumerate(names):
        p = number(prices[index]) if len(prices) == len(names) else None
        p = p if p is not None and 0 <= p <= 1 else None
        outcomes.append(
            dict(
                token_id=str(ids[index]) if compatible else "",
                outcome=str(name),
                price=p,
                condition_id=condition,
                question=str(raw.get("question") or "Unnamed market"),
            )
        )
    if not outcomes:
        return None
    return dict(
        id=str(raw.get("id") or condition),
        condition_id=condition,
        question=str(raw.get("question") or "Unnamed market"),
        label=str(raw.get("groupItemTitle") or raw.get("question") or "Outcome"),
        outcomes=outcomes,
        image=image_url(raw.get("image") or raw.get("icon")),
        slug=raw.get("slug"),
        volume=number(raw.get("volumeNum", raw.get("volume"))),
        volume_24hr=number(raw.get("volume24hr")),
        liquidity=number(raw.get("liquidityNum", raw.get("liquidity"))),
        end_date=raw.get("endDate"),
        best_bid=number(raw.get("bestBid")),
        best_ask=number(raw.get("bestAsk")),
        spread=number(raw.get("spread")),
        description=str(raw.get("description") or ""),
        sports_type=raw.get("sportsMarketType"),
        tradable=tradable,
        trade_warning=None
        if tradable
        else "Not currently available through this trading connection"
        if compatible
        else "This market uses an unsupported or unavailable token format",
    )


def normalize_event(raw):
    if (
        not isinstance(raw, dict)
        or raw.get("closed") is True
        or raw.get("archived") is True
        or raw.get("active") is False
    ):
        return None
    markets = [m for r in array(raw.get("markets")) if (m := normalize_market(r)) is not None]
    if not markets:
        return None
    return dict(
        id=str(raw.get("id") or raw.get("slug")),
        title=str(raw.get("title") or "Unnamed event"),
        slug=raw.get("slug"),
        image=image_url(raw.get("image") or raw.get("icon")),
        description=str(raw.get("description") or ""),
        resolution_source=str(raw.get("resolutionSource") or ""),
        volume=number(raw.get("volume")),
        volume_24hr=number(raw.get("volume24hr")),
        liquidity=number(raw.get("liquidity")),
        end_date=raw.get("endDate"),
        live=raw.get("live") is True,
        markets=markets,
        market_count=len(markets),
        tags=[
            dict(slug=str(t["slug"]), label=str(t.get("label") or t["slug"]))
            for t in array(raw.get("tags"))
            if isinstance(t, dict) and t.get("slug")
        ],
    )


class PolymarketDiscovery:
    def __init__(self, transport=None):
        self.http = httpx.AsyncClient(
            base_url="https://gamma-api.polymarket.com",
            timeout=httpx.Timeout(12, connect=4),
            transport=transport,
            headers={"Accept": "application/json"},
            follow_redirects=False,
        )
        self.history_http = httpx.AsyncClient(
            base_url="https://clob.polymarket.com",
            timeout=httpx.Timeout(12, connect=4),
            transport=transport,
            headers={"Accept": "application/json"},
            follow_redirects=False,
        )
        self.cache = OrderedDict()

    async def close(self):
        await self.http.aclose()
        await self.history_http.aclose()

    async def get(self, path, params=None, history=False):
        key = (history, path, tuple(sorted((params or {}).items())))
        for stale_key in [k for k, v in self.cache.items() if time.monotonic() - v[0] >= 15]:
            self.cache.pop(stale_key, None)
        cached = self.cache.get(key)
        if cached and time.monotonic() - cached[0] < 15:
            self.cache.move_to_end(key)
            return cached[1]
        for attempt in range(3):
            try:
                response = await (self.history_http if history else self.http).get(path, params=params)
                if response.status_code not in {429, 502, 503, 504} or attempt == 2:
                    response.raise_for_status()
                    data = response.json()
                    self.cache[key] = (time.monotonic(), data)
                    while len(self.cache) > 16:
                        self.cache.popitem(last=False)
                    return data
            except httpx.TransportError:
                if attempt == 2:
                    raise
            await asyncio.sleep(0.3 * (2**attempt))

    async def events(self, query="", category="", sort="trending", page=1, limit=24):
        if query:
            params = {
                "q": query,
                "events_status": "active",
                "limit_per_type": limit,
                "page": page,
                "search_tags": "false",
                "search_profiles": "false",
                "keep_closed_markets": 0,
            }
            if category:
                params["events_tag"] = category
            result = await self.get("/public-search", params)
            if not isinstance(result, dict) or not isinstance(result.get("events") or [], list):
                raise ValueError("Invalid search response")
            raw = result.get("events") or []
            more = bool((result.get("pagination") or {}).get("hasMore"))
        else:
            order, ascending = SORTS[sort]
            params = {
                "active": "true",
                "closed": "false",
                "archived": "false",
                "limit": limit + 1,
                "offset": (page - 1) * limit,
                "order": order,
                "ascending": str(ascending).lower(),
            }
            if category:
                params["tag_slug"] = category
            if sort == "ending":
                params["end_date_min"] = datetime.now(UTC).isoformat()
            raw = await self.get("/events", params)
            if not isinstance(raw, list):
                raise ValueError("Invalid events response")
            more = len(raw) > limit
            raw = raw[:limit]
        events = [e for r in raw if (e := normalize_event(r)) is not None]
        # Sports events can contain hundreds of derivative markets. Keep
        # feed cards small; details retain every normalized open market.
        for event in events:
            event["markets"].sort(
                key=lambda m: (m.get("sports_type") == "moneyline", m.get("volume_24hr") or 0), reverse=True
            )
            event["markets"] = [{**m, "description": ""} for m in event["markets"][:3]]
            event["description"] = ""
        return dict(
            events=events,
            page=page,
            limit=limit,
            has_more=more,
            source="Polymarket Gamma",
            fetched_at=datetime.now(UTC).isoformat(),
            sort="relevance" if query else sort,
            categories=CATEGORIES,
        )

    async def event(self, event_id):
        result = normalize_event(await self.get(f"/events/{event_id}"))
        if result is None:
            raise ValueError("Event is no longer active")
        return result

    async def prices(self, token_ids):
        from app.services.discovery_prices import book_quote, tokens_from

        tokens = tokens_from(token_ids)
        fetched_at = datetime.now(UTC).isoformat()
        # POST /books is a public batch read, unrelated to exchange order writes.
        response = await self.history_http.post("/books", json=[{"token_id": token} for token in tokens])
        response.raise_for_status()
        books = response.json()
        if not isinstance(books, list):
            raise ValueError("Invalid public books response")
        quotes = {}
        for book in books:
            if isinstance(book, dict) and str(book.get("asset_id")) in tokens:
                quotes[str(book["asset_id"])] = book_quote(book, fetched_at)
        missing = [t for t in tokens if t not in quotes]
        for token in missing:
            quotes[token] = book_quote({"asset_id": token, "bids": [], "asks": []}, fetched_at)
        return {"prices": list(quotes.values()), "missing_tokens": missing}

    async def price_history(self, token_id, time_range="1d"):
        span, fidelity = HISTORY_RANGES[time_range]
        end = int(time.time())
        start = end - span if span else 0
        result = await self.get(
            "/prices-history", {"market": token_id, "interval": time_range, "fidelity": fidelity}, history=True
        )
        if not isinstance(result, dict) or not isinstance(result.get("history"), list):
            raise ValueError("Unsupported historical-price response")
        points, skipped = normalize_history(result["history"], start, end)
        return dict(
            token_id=token_id,
            time_range=time_range,
            history=points,
            start=start,
            end=end,
            resolution_minutes=fidelity,
            skipped_count=skipped,
            source="Polymarket CLOB",
            fetched_at=datetime.now(UTC).isoformat(),
        )


HISTORY_RANGES = {
    "1h": (3600, 1),
    "6h": (21600, 1),
    "1d": (86400, 5),
    "1w": (604800, 30),
    "1m": (2592000, 180),
    "max": (None, 1440),
}


def normalize_history(rows, start, end):
    values = {}
    skipped = 0
    for row in rows:
        if not isinstance(row, dict) or isinstance(row.get("t"), bool) or isinstance(row.get("p"), bool):
            skipped += 1
            continue
        stamp, price = number(row.get("t")), number(row.get("p"))
        if stamp is None or price is None or not 0 <= price <= 1 or not start <= stamp <= end or stamp <= 0:
            skipped += 1
            continue
        values[int(stamp)] = price
    return [dict(t=t, p=p) for t, p in sorted(values.items())], skipped
