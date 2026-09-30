"""Live-trading safety gate for endpoints that place real orders.

Mirrors the original CLI scripts' double-key pattern
(``if args.live and os.environ.get("LIVE_TRADING") != "1"``): an
environment-level opt-in (``LIVE_TRADING=1``, set per deployment, never
committed) plus an explicit per-request ``confirm: true`` the frontend must
send after showing the user exactly what will be ordered. Neither key alone
is sufficient, and both are checked server-side regardless of what the
frontend sends.
"""
from __future__ import annotations

from fastapi import HTTPException

from app.config import get_settings


def assert_live_confirmed(confirm: bool) -> None:
    settings = get_settings()
    if str(settings.live_trading) != "1":
        raise HTTPException(
            status_code=403,
            detail="live trading is disabled for this deployment (LIVE_TRADING != 1)",
        )
    if not confirm:
        raise HTTPException(
            status_code=400,
            detail="this action places a real order; resubmit with confirm=true",
        )
