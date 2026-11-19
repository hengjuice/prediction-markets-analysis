from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/discovery", tags=["public-polymarket"])


@router.get("/events")
async def events(
    request: Request,
    q: str = Query("", max_length=200),
    category: Literal[
        "", "politics", "sports", "crypto", "finance", "economics", "tech", "pop-culture", "world", "science"
    ] = "",
    sort: Literal["trending", "volume", "newest", "ending"] = "trending",
    page: int = Query(1, ge=1, le=1000),
    limit: int = Query(24, ge=1, le=50),
):
    try:
        return await request.app.state.polymarket_discovery.events(q.strip(), category, sort, page, limit)
    except (httpx.HTTPError, ValueError, TypeError, KeyError) as error:
        raise HTTPException(502, "Polymarket discovery is temporarily unavailable. Please retry.") from error


@router.get("/events/{event_id}")
async def event(request: Request, event_id: str):
    if not event_id.isdigit() or len(event_id) > 30:
        raise HTTPException(422, "Invalid event ID")
    try:
        return await request.app.state.polymarket_discovery.event(event_id)
    except httpx.HTTPStatusError as error:
        raise HTTPException(
            404 if error.response.status_code == 404 else 502, "Event unavailable on Polymarket"
        ) from error
    except (httpx.HTTPError, ValueError, TypeError, KeyError) as error:
        raise HTTPException(502, "Unable to refresh this Polymarket event") from error


@router.get("/history/{token_id}")
async def history(request: Request, token_id: str, time_range: Literal["1h", "6h", "1d", "1w", "1m", "max"] = "1d"):
    if not token_id.isdigit() or not 1 <= len(token_id) <= 100:
        raise HTTPException(422, "A valid CLOB outcome token is required")
    try:
        return await request.app.state.polymarket_discovery.price_history(token_id, time_range)
    except (httpx.HTTPError, ValueError, TypeError, KeyError) as error:
        raise HTTPException(502, "Polymarket price history is temporarily unavailable. Please retry.") from error


class PriceRequest(BaseModel):
    token_ids: list[str] = Field(min_length=1, max_length=200)


@router.post("/prices")
async def prices(body: PriceRequest, request: Request):
    from app.services.discovery_prices import tokens_from

    try:
        tokens = tokens_from(body.token_ids)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    try:
        return await request.app.state.polymarket_discovery.prices(tokens)
    except (httpx.HTTPError, ValueError, TypeError, KeyError) as error:
        raise HTTPException(502, "Live Polymarket prices are temporarily unavailable") from error
