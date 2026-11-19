"""Owns the single background asyncio task that runs the monitor loop."""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.clients.trading_desk_client import TradingDeskClient
from app.db.models import OrderSubmission, PendingOrder
from app.db.models import Position as PositionRow
from app.monitor.broadcaster import Broadcaster
from app.monitor.loop import DEFAULT_POLL_SECONDS, PollInterval, monitor_loop
from app.services.managed_positions import reconcile_positions, recover_positions
from app.services.order_reconciliation import reconcile_open_orders


class MonitorManager:
    def __init__(
        self,
        client: TradingDeskClient,
        session_factory: async_sessionmaker[AsyncSession],
        poll_seconds: float = DEFAULT_POLL_SECONDS,
    ) -> None:
        self.client = client
        self.session_factory = session_factory
        self.poll_interval = PollInterval(poll_seconds)
        self.broadcaster = Broadcaster()
        self._task: asyncio.Task | None = None

    @property
    def poll_seconds(self) -> float:
        return self.poll_interval.seconds

    def set_poll_seconds(self, value: float) -> None:
        """Change the running loop's cadence without restarting it — the
        loop reads ``self.poll_interval.seconds`` fresh every cycle."""
        if value <= 0:
            raise ValueError("poll_seconds must be positive")
        self.poll_interval.seconds = value

    @property
    def is_running(self) -> bool:
        return self._task is not None and not self._task.done()

    async def start(self) -> None:
        async with self.session_factory() as session:
            try:
                await reconcile_open_orders(self.client, session)
            except Exception:
                await session.rollback()
                logging.getLogger(__name__).exception("Startup order reconciliation failed; monitor will retry")
            await reconcile_positions(self.client, session)
            has_open = await session.scalar(select(PositionRow.id).where(PositionRow.status == "OPEN").limit(1))
            if has_open is None:
                recovered = await recover_positions(self.client, session)
                allowed_tokens = set(
                    await session.scalars(select(PendingOrder.token_id).where(PendingOrder.purpose == "open"))
                )
                # Only previously approved managed entry orders are eligible
                # for recovery; arbitrary historical wallet fills stay unmanaged.
                for submission in (
                    await session.scalars(
                        select(OrderSubmission).where(
                            OrderSubmission.operation.in_(["open", "strategy:managed_team_bets"])
                        )
                    )
                ).all():
                    if submission.exchange_order_id and submission.request_json.get("side", "buy") == "buy":
                        for request in submission.exchange_requests_json or []:
                            body = request.get("body") or {}
                            if body.get("side") == "buy" and body.get("token_id"):
                                allowed_tokens.add(body["token_id"])
                unmanaged_tokens = set(
                    await session.scalars(select(PendingOrder.token_id).where(PendingOrder.purpose == "unmanaged"))
                )
                for position in recovered:
                    if position.token_id in unmanaged_tokens or position.token_id not in allowed_tokens:
                        continue
                    existing = await session.scalar(
                        select(PositionRow).where(PositionRow.token_id == position.token_id)
                    )
                    if existing is not None:
                        # Already have a (closed) record for this token — e.g. dust
                        # shares left over after a sell. Don't resurrect it as a
                        # new OPEN row; leave the existing closed record alone.
                        continue
                    session.add(
                        PositionRow(
                            token_id=position.token_id,
                            condition_id=position.condition_id or None,
                            strategy="managed_team_bets",
                            team=position.team,
                            question=position.question,
                            entry_price=position.entry_price,
                            shares=position.shares,
                            status="OPEN",
                        )
                    )
                await session.commit()

        self._task = asyncio.create_task(
            monitor_loop(self.client, self.session_factory, self.broadcaster, self.poll_interval)
        )

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
