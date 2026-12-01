import asyncio
import logging
from datetime import UTC, datetime

from sqlalchemy import select

from app.db.models import RunLog, StrategyConfig
from app.services.fill_ledger import account_key
from app.services.quotes import get_market_prices


class WatchWorker:
    def __init__(self, client, factory):
        self.client, self.factory, self.task = client, factory, None

    async def start(self):
        self.task = asyncio.create_task(self.run())

    async def stop(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    async def run(self):
        while True:
            try:
                async with self.factory() as session:
                    await self.check(session)
            except asyncio.CancelledError:
                raise
            except Exception:
                logging.getLogger(__name__).exception("Watchlist refresh failed; retrying")
            await asyncio.sleep(30)

    async def check(self, session):
        key = account_key(self.client)
        rows = (await session.scalars(select(StrategyConfig).where(StrategyConfig.strategy_key.like("watch:%")))).all()
        entries = [(row.id, row.config_json) for row in rows]
        for row_id, config in entries:
            if config.get("account") != key:
                continue
            watch = config["watch"]
            try:
                prices = await asyncio.wait_for(get_market_prices(self.client, watch["token_id"]), timeout=5)
                last = prices["last_price"]
                tests = {}
                if last is not None:
                    if watch.get("above") is not None:
                        tests["Price above target"] = last >= watch["above"]
                    if watch.get("below") is not None:
                        tests["Price below target"] = last <= watch["below"]
                if watch.get("max_spread") is not None and prices["spread"] is not None:
                    tests["Spread widened"] = prices["spread"] >= watch["max_spread"]
                if watch.get("min_depth") is not None:
                    book = await asyncio.wait_for(self.client.orderbook(watch["token_id"]), timeout=5)
                    depth = min(
                        sum(float(r["size"]) * float(r["price"]) for r in book.get(side, []))
                        for side in ["bids", "asks"]
                    )
                    tests["Low displayed liquidity"] = depth < watch["min_depth"]
                if watch.get("condition_id") and watch.get("ending_within_hours") is not None:
                    detail = await asyncio.wait_for(self.client.market_detail(watch["condition_id"]), timeout=5)
                    raw = detail.get("end_date_iso") or detail.get("end_date")
                    if raw:
                        end = datetime.fromisoformat(raw.replace("Z", "+00:00"))
                        tests["Market ending soon"] = (
                            0 <= (end - datetime.now(UTC)).total_seconds() <= watch["ending_within_hours"] * 3600
                        )
                triggered = [name for name, active in tests.items() if active]
                for name in set(triggered) - set(config.get("triggered", [])):
                    session.add(
                        RunLog(
                            strategy_key="watchlist",
                            action="watch_alert",
                            payload_json={"account": key},
                            result_json={
                                "label": watch["label"],
                                "token_id": watch["token_id"],
                                "message": name,
                                "price": last,
                            },
                            live=False,
                        )
                    )
                row = await session.get(StrategyConfig, row_id, populate_existing=True)
                if row is None:
                    continue
                if row.config_json.get("watch") != watch:
                    continue  # A user edited this watch while its read was in flight.
                row.config_json = {**config, "triggered": triggered}
                await session.commit()
            except asyncio.CancelledError:
                raise
            except Exception:
                await session.rollback()
                logging.getLogger(__name__).warning("A watch could not refresh; previous alert state retained")
