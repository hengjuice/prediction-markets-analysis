"""Read-only execution history worker, independent of position monitoring."""

import asyncio
import hashlib
import logging
from datetime import UTC, datetime

from sqlalchemy import select

from app.db.models import ExecutionMarketMetadata
from app.services.execution_accounting import apply_confirmed_accounting
from app.services.fill_ledger import account_key, cached_fills, sync_fill_page, utc

logger = logging.getLogger(__name__)


async def refresh_market_metadata(client, session):
    key = account_key(client)
    fills = await cached_fills(client, session)
    conditions = {fill.condition_id for fill in fills if fill.condition_id}
    cached = {
        row.condition_id: row
        for row in (
            await session.scalars(select(ExecutionMarketMetadata).where(ExecutionMarketMetadata.account_key == key))
        ).all()
    }
    now = datetime.now(UTC)
    todo = sorted(
        (
            condition
            for condition in conditions
            if condition not in cached or (now - utc(cached[condition].checked_at)).total_seconds() >= 300
        ),
        key=lambda condition: (
            utc(cached[condition].checked_at) if condition in cached else datetime.min.replace(tzinfo=UTC)
        ),
    )[:20]
    semaphore = asyncio.Semaphore(4)

    async def read(condition):
        async with semaphore:
            try:
                data = await asyncio.wait_for(client.market_detail(condition), timeout=5)
                return condition, data if isinstance(data, dict) else None
            except Exception:
                return condition, None

    for condition, data in await asyncio.gather(*(read(condition) for condition in todo)):
        if data is None:
            continue
        row = cached.get(condition)
        if row is None:
            row = ExecutionMarketMetadata(
                cache_key=hashlib.sha256(f"{key}|{condition}".encode()).hexdigest(),
                account_key=key,
                condition_id=condition,
                data_json=data,
                checked_at=now,
            )
            session.add(row)
        else:
            row.data_json, row.checked_at = data, now
    await session.commit()


class FillSyncManager:
    def __init__(self, client, session_factory):
        self.client, self.session_factory = client, session_factory
        self._task = None
        self._wake = asyncio.Event()

    def request_sync(self):
        self._wake.set()

    async def start(self):
        self._task = asyncio.create_task(self._run())

    async def stop(self):
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _run(self):
        while True:
            force = self._wake.is_set()
            self._wake.clear()
            status = "ERROR"
            try:
                async with self.session_factory() as session:
                    status = await sync_fill_page(self.client, session, force=force)
                if status == "IDLE":
                    async with self.session_factory() as session:
                        await refresh_market_metadata(self.client, session)
                        await apply_confirmed_accounting(self.client, session)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Execution ledger refresh failed; trading monitor continues")
            delay = 1 if status == "SCANNING" else 10 if status == "ERROR" else 60
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=delay)
            except TimeoutError:
                pass
