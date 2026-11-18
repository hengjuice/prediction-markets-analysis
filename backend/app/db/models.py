from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Position(Base):
    __tablename__ = "positions"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_id: Mapped[str] = mapped_column(String, unique=True, index=True)
    condition_id: Mapped[str | None] = mapped_column(String, nullable=True)
    strategy: Mapped[str] = mapped_column(String, default="managed_team_bets")
    team: Mapped[str] = mapped_column(String)
    question: Mapped[str] = mapped_column(String)
    stop_loss_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    take_profit_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    trailing_stop: Mapped[float | None] = mapped_column(Float, nullable=True)
    trailing_high_water: Mapped[float | None] = mapped_column(Float, nullable=True)
    entry_price_source: Mapped[str] = mapped_column(String, default="estimate", server_default="estimate")
    exit_price_source: Mapped[str | None] = mapped_column(String, nullable=True)
    entry_fee_basis: Mapped[float | None] = mapped_column(Float, nullable=True)
    entry_price: Mapped[float] = mapped_column(Float)
    shares: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String, default="OPEN")
    stop_loss: Mapped[float] = mapped_column(Float, default=0.20)
    take_profit: Mapped[float] = mapped_column(Float, default=0.50)
    exit_request_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    close_by: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    exit_price: Mapped[float | None] = mapped_column(Float, nullable=True)


class PendingOrder(Base):
    __tablename__ = "pending_orders"

    id: Mapped[int] = mapped_column(primary_key=True)
    clob_order_id: Mapped[str] = mapped_column(String, unique=True, index=True)
    token_id: Mapped[str] = mapped_column(String, index=True)
    condition_id: Mapped[str | None] = mapped_column(String, nullable=True)
    side: Mapped[str] = mapped_column(String)
    price: Mapped[float] = mapped_column(Float)
    size: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String, default="OPEN")
    filled_size: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    confirmed_size: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    average_fill_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    confirmed_fees: Mapped[float | None] = mapped_column(Float, nullable=True)
    stop_loss_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    take_profit_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    trailing_stop: Mapped[float | None] = mapped_column(Float, nullable=True)
    time_in_force: Mapped[str] = mapped_column(String, default="GTC", server_default="GTC")
    expiration: Mapped[int | None] = mapped_column(nullable=True)
    purpose: Mapped[str] = mapped_column(String)
    question: Mapped[str] = mapped_column(String)
    outcome: Mapped[str] = mapped_column(String)
    position_id: Mapped[int | None] = mapped_column(nullable=True)
    stop_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    take_profit: Mapped[float | None] = mapped_column(Float, nullable=True)
    strategy: Mapped[str] = mapped_column(String, default="managed_manual")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )
    filled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PortfolioSnapshot(Base):
    __tablename__ = "portfolio_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    cash_balance: Mapped[float | None] = mapped_column(Float, nullable=True)
    positions_value: Mapped[float] = mapped_column(Float, default=0.0)
    total_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)


class RunLog(Base):
    __tablename__ = "run_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    strategy_key: Mapped[str] = mapped_column(String, index=True)
    action: Mapped[str] = mapped_column(String)
    payload_json: Mapped[dict] = mapped_column(JSON, default=dict)
    result_json: Mapped[dict] = mapped_column(JSON, default=dict)
    live: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class StrategyConfig(Base):
    __tablename__ = "strategy_configs"

    id: Mapped[int] = mapped_column(primary_key=True)
    strategy_key: Mapped[str] = mapped_column(String, unique=True, index=True)
    config_json: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


class OrderSubmission(Base):
    __tablename__ = "order_submissions"

    request_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    operation: Mapped[str] = mapped_column(String(128))
    fingerprint: Mapped[str] = mapped_column(String(64))
    request_json: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(32), index=True)
    response_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error_code: Mapped[int | None] = mapped_column(nullable=True)
    error_message: Mapped[str | None] = mapped_column(String, nullable=True)
    exchange_requests_json: Mapped[list] = mapped_column(JSON, default=list)
    exchange_response_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    exchange_order_id: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class ExecutionFill(Base):
    __tablename__ = "execution_fills"
    fill_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_key: Mapped[str] = mapped_column(String(64), index=True)
    trade_id: Mapped[str] = mapped_column(String)
    order_id: Mapped[str] = mapped_column(String, index=True)
    token_id: Mapped[str] = mapped_column(String, index=True)
    condition_id: Mapped[str | None] = mapped_column(String, nullable=True)
    side: Mapped[str] = mapped_column(String)
    role: Mapped[str] = mapped_column(String)
    size: Mapped[str] = mapped_column(String)
    price: Mapped[str] = mapped_column(String)
    fee: Mapped[str | None] = mapped_column(String, nullable=True)
    fee_source: Mapped[str | None] = mapped_column(String, nullable=True)
    outcome: Mapped[str | None] = mapped_column(String, nullable=True)
    matched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    raw_json: Mapped[dict] = mapped_column(JSON)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class FillSyncState(Base):
    __tablename__ = "fill_sync_states"
    account_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    status: Mapped[str] = mapped_column(String, default="SCANNING")
    next_cursor: Mapped[str | None] = mapped_column(String, nullable=True)
    seen_cursors_json: Mapped[list] = mapped_column(JSON, default=list)
    maker_identities_json: Mapped[list] = mapped_column(JSON, default=list)
    last_complete_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(String, nullable=True)
    skipped_count: Mapped[int] = mapped_column(default=0)
    page_count: Mapped[int] = mapped_column(default=0)


class ExecutionMarketMetadata(Base):
    __tablename__ = "execution_market_metadata"
    cache_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_key: Mapped[str] = mapped_column(String(64))
    condition_id: Mapped[str] = mapped_column(String)
    data_json: Mapped[dict] = mapped_column(JSON)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
