import asyncio
import json
import time
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.db.models import Position
from app.monitor import position_prices as module
from app.monitor.broadcaster import Broadcaster
from tests.test_trading_features import database_case


def test_stream_subscribes_only_to_open_positions():
    async def case(session, factory):
        for token, status in [("held", "OPEN"), ("closed", "CLOSED_MANUAL")]:
            session.add(
                Position(token_id=token, team="Team", question="Question", entry_price=0.5, shares=5, status=status)
            )
        await session.commit()
        assert await module.PositionPrices(factory, None).tokens() == {"held"}

    database_case(case)


def test_public_stream_multiplexes_batches_and_never_needs_trading_credentials(monkeypatch):
    async def run():
        event = {
            "event_type": "price_change",
            "timestamp": str(int(time.time() * 1000)),
            "price_changes": [
                {"asset_id": "owned", "best_bid": ".45", "best_ask": ".5"},
                {"asset_id": "other", "best_bid": ".8", "best_ask": ".9"},
            ],
        }
        frames = [json.dumps(event)]

        async def recv():
            if frames:
                return frames.pop(0)
            await asyncio.Event().wait()

        ws = SimpleNamespace(send=AsyncMock(), recv=recv)

        class Connection:
            async def __aenter__(self):
                return ws

            async def __aexit__(self, *args):
                pass

        monkeypatch.setattr(module, "connect", lambda *args, **kwargs: Connection())
        broadcaster = SimpleNamespace(broadcast=AsyncMock())
        worker = module.PositionPrices(None, broadcaster)
        worker.tokens = AsyncMock(return_value={"owned"})
        await worker.start()
        try:
            await asyncio.sleep(0.25)
            sent = json.loads(ws.send.call_args_list[0].args[0])
            assert sent["assets_ids"] == ["owned"] and "auth" not in sent
            message = broadcaster.broadcast.call_args.args[0]
            assert message["type"] == "position_prices" and len(message["prices"]) == 1
            assert message["prices"][0]["token_id"] == "owned" and message["prices"][0]["best_bid"] == 0.45
        finally:
            await worker.stop()

    asyncio.run(run())


def test_flush_rejects_stale_and_crossed_quotes():
    async def run():
        broadcaster = SimpleNamespace(broadcast=AsyncMock())
        worker = module.PositionPrices(None, broadcaster)
        worker.states = {
            "stale": {"best_bid": 0.4, "_timestamp": time.time() - 60},
            "crossed": {"best_bid": 0.6, "best_ask": 0.5, "_timestamp": time.time()},
        }
        task = asyncio.create_task(worker.flush({"stale", "crossed"}))
        try:
            await asyncio.sleep(0.25)
            broadcaster.broadcast.assert_not_awaited()
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(run())


def test_new_connection_gets_cached_snapshot_and_latest_prices_without_poll_wait():
    async def run():
        broadcaster = Broadcaster()
        await broadcaster.broadcast({"type": "snapshot", "positions": [{"id": 1, "opened_at": "2026-11-17T00:00:00"}]})
        await broadcaster.broadcast(
            {
                "type": "position_prices",
                "prices": [{"token_id": "token", "best_bid": 0.5, "fetched_at": datetime.now(UTC).isoformat()}],
            }
        )
        ws = SimpleNamespace(accept=AsyncMock(), send_json=AsyncMock())
        ws.__hash__ = lambda self: id(self)

        class Socket:
            accept = ws.accept
            send_json = ws.send_json

        await broadcaster.connect(Socket())
        assert [c.args[0]["type"] for c in ws.send_json.call_args_list] == ["snapshot", "position_prices"]

    asyncio.run(run())


def test_reconnect_cache_never_resurrects_resolved_rows_from_inflight_snapshot():
    async def run():
        broadcaster = Broadcaster()
        snapshot = {"type": "snapshot", "positions": [{"id": 1, "opened_at": "2026-11-17T00:00:00"}]}
        await broadcaster.broadcast(snapshot)
        await broadcaster.broadcast(
            {"type": "positions_resolved", "position_ids": [1], "closed_at": "2026-11-18T00:00:00+00:00"}
        )
        await broadcaster.broadcast(snapshot)

        class Socket:
            accept = AsyncMock()
            send_json = AsyncMock()

        ws = Socket()
        await broadcaster.connect(ws)
        assert ws.send_json.call_args.args[0]["positions"] == []

    asyncio.run(run())
