"""Resolution checks independent of slow order/price polling; no exchange writes."""

import asyncio
import hashlib
import logging
from datetime import UTC, datetime

from sqlalchemy import select

from app.db.models import ExecutionMarketMetadata, Position
from app.services.fill_ledger import account_key
from app.services.order_lock import order_state_lock


def settlement_price(detail, token_id):
    if not isinstance(detail, dict) or detail.get("closed") is not True:
        return None
    tokens = detail.get("tokens")
    if not isinstance(tokens, list) or not any(isinstance(t, dict) and t.get("winner") is True for t in tokens):
        return None
    owned = next((t for t in tokens if isinstance(t, dict) and str(t.get("token_id")) == token_id), None)
    if owned is None or not isinstance(owned.get("winner"), bool):
        return None
    return 1.0 if owned["winner"] else 0.0


async def refresh_resolutions(client, factory):
    async with factory() as session:
        rows = (await session.scalars(select(Position).where(Position.status == "OPEN"))).all()
        candidates = [(r.id, r.token_id, r.condition_id) for r in rows if r.condition_id]
    conditions = sorted({condition for _, _, condition in candidates})
    semaphore = asyncio.Semaphore(4)

    async def read(condition):
        async with semaphore:
            try:
                return condition, await asyncio.wait_for(client.market_detail(condition), timeout=4)
            except Exception:
                return condition, None

    details = dict(await asyncio.gather(*(read(c) for c in conditions)))
    closed = []
    now = datetime.now(UTC)
    async with order_state_lock:
        async with factory() as session:
            for position_id, token, condition in candidates:
                detail = details.get(condition)
                payout = settlement_price(detail, token)
                if payout is None:
                    continue
                row = await session.get(Position, position_id)
                if row is None or row.status != "OPEN" or row.token_id != token or row.condition_id != condition:
                    continue
                row.status = "CLOSED_RESOLVED"
                row.closed_at = now
                row.closed_reason = "Market resolved"
                row.exit_price, row.exit_price_source = payout, "resolution"
                # Cache the same verified response so history need not wait
                # for the slower all-account metadata backfill.
                key = account_key(client)
                cache_key = hashlib.sha256(f"{key}|{condition}".encode()).hexdigest()
                cached = await session.get(ExecutionMarketMetadata, cache_key)
                if cached is None:
                    session.add(
                        ExecutionMarketMetadata(
                            cache_key=cache_key,
                            account_key=key,
                            condition_id=condition,
                            data_json=detail,
                            checked_at=now,
                        )
                    )
                else:
                    cached.data_json, cached.checked_at = detail, now
                closed.append(row.id)
            await session.commit()
    return {"type": "positions_resolved", "position_ids": closed, "closed_at": now.isoformat()}


class ResolutionSync:
    def __init__(self, client, factory, broadcaster, wake_monitor):
        self.client, self.factory, self.broadcaster, self.wake_monitor = client, factory, broadcaster, wake_monitor
        self.task = None

    async def start(self):
        self.task = asyncio.create_task(self.run())

    async def stop(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    async def run(self):
        while True:
            try:
                event = await refresh_resolutions(self.client, self.factory)
                if event["position_ids"]:
                    await self.broadcaster.broadcast(event)
                    self.wake_monitor.set()
            except asyncio.CancelledError:
                raise
            except Exception:
                logging.getLogger(__name__).exception("Resolution check failed; retrying")
            await asyncio.sleep(5)
