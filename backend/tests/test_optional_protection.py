from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from app import safety
from app.api.positions import adjust_risk
from app.db.models import Position
from app.monitor import loop
from app.schemas.pending_order import EditPendingOrderRequest
from app.schemas.position import OpenPositionRequest, RiskAdjustRequest
from app.services.advanced_order_rules import fixed_exit_reason
from app.services.managed_positions import Position as Candidate
from app.services.managed_positions import _upsert_position
from app.services.pending_orders import apply_order_fill, edit_pending_order
from tests.test_trading_features import database_case, pending


@pytest.mark.parametrize(
    "stop,profit,price,expected",
    [
        (False, False, 0.1, None),
        (False, False, 1, None),
        (True, False, 0.3, "Stop-loss"),
        (True, False, 0.9, None),
        (False, True, 0.3, None),
        (False, True, 0.8, "Take-profit"),
        (True, True, 0.3, "Stop-loss"),
        (True, True, 0.8, "Take-profit"),
    ],
)
def test_only_enabled_fixed_protection_can_trigger(stop, profit, price, expected):
    row = SimpleNamespace(
        entry_price=0.5, stop_loss=0.2, take_profit=0.5, stop_loss_enabled=stop, take_profit_enabled=profit
    )
    assert fixed_exit_reason(row, price) == expected


def test_disabled_thresholds_need_no_numeric_override_and_false_is_a_valid_edit():
    body = OpenPositionRequest(
        request_id="optional-risk-order",
        token_id="token",
        condition_id="condition",
        question="Question",
        outcome="Yes",
        stake=5,
        stop_loss_enabled=False,
        take_profit_enabled=False,
    )
    assert body.stop_loss is None and body.take_profit is None
    assert body.stop_loss_enabled is False and body.take_profit_enabled is False
    assert EditPendingOrderRequest(stop_loss_enabled=False).stop_loss_enabled is False


def test_market_position_is_created_with_protection_off_in_first_commit():
    async def case(session, factory):
        await _upsert_position(
            session,
            Candidate("Team", "Question", "token", 0.5, 5),
            protection={"stop_loss_enabled": False, "take_profit_enabled": False},
        )
        async with factory() as reader:
            row = await reader.scalar(select(Position))
            assert row.stop_loss_enabled is False and row.take_profit_enabled is False
            assert fixed_exit_reason(row, 0.1) is None

    database_case(case)


def test_entry_fills_and_reentry_preserve_disabled_switches():
    async def case(session, factory):
        order = pending(purpose="open", stop_loss_enabled=False, take_profit_enabled=False, trailing_stop=0.05)
        session.add(order)
        await session.commit()
        await apply_order_fill(session, order, False, False, 2)
        row = await session.scalar(select(Position))
        assert row.stop_loss_enabled is False and row.take_profit_enabled is False and row.trailing_stop == 0.05
        # A subsequent partial fill must not restore default fixed protection.
        await apply_order_fill(session, order, True, False, 5)
        assert row.shares == 5 and row.stop_loss_enabled is False and row.take_profit_enabled is False
        row.status = "CLOSED_MANUAL"
        await session.commit()
        reentry = pending(clob_order_id="reentry", purpose="open", stop_loss_enabled=False, take_profit_enabled=True)
        session.add(reentry)
        await session.commit()
        await apply_order_fill(session, reentry, True, False, 5)
        assert row.status == "OPEN" and row.stop_loss_enabled is False and row.take_profit_enabled is True

    database_case(case)


def test_switch_only_edits_save_locally_and_existing_thresholds_can_be_reenabled():
    async def case(session, factory):
        order = pending(purpose="open")
        session.add(order)
        row = Position(token_id="position", team="Team", question="Question", entry_price=0.5, shares=5, status="OPEN")
        session.add(row)
        await session.commit()
        await edit_pending_order(SimpleNamespace(), session, order, stop_loss_enabled=False, take_profit_enabled=False)
        assert order.stop_loss_enabled is False and order.take_profit_enabled is False
        await adjust_risk(row.id, RiskAdjustRequest(stop_loss_enabled=False, take_profit_enabled=False), session)
        assert fixed_exit_reason(row, 0.1) is None and fixed_exit_reason(row, 1) is None
        await adjust_risk(row.id, RiskAdjustRequest(stop_loss_enabled=True), session)
        assert fixed_exit_reason(row, 0.1) == "Stop-loss" and row.take_profit_enabled is False

    database_case(case)


@pytest.mark.parametrize("trailing,expected", [(None, "OPEN"), (0.1, "CLOSED_TRAILING")])
def test_monitor_all_off_never_sells_but_standalone_trail_still_works(monkeypatch, trailing, expected):
    monkeypatch.setattr(safety, "get_settings", lambda: SimpleNamespace(live_trading="1"))
    monkeypatch.setattr(loop, "_fetch_price_and_metadata", AsyncMock(return_value=(0.1, {})))
    monkeypatch.setattr(loop, "account_summary", AsyncMock(return_value={"balance": 100}))
    monkeypatch.setattr(loop, "trailing_bid", AsyncMock(return_value=0.7))

    async def passthrough(session, client, request_id, operation, payload, callback):
        return await callback(client)

    monkeypatch.setattr(loop, "execute_submission", passthrough)

    async def case(session, factory):
        row = Position(
            token_id="token",
            team="Team",
            question="Question",
            entry_price=0.5,
            shares=5,
            status="OPEN",
            stop_loss_enabled=False,
            take_profit_enabled=False,
            trailing_stop=trailing,
            trailing_high_water=0.8 if trailing else None,
        )
        session.add(row)
        await session.commit()
        client = SimpleNamespace(
            list_open_orders=AsyncMock(return_value=[]), place_market_order=AsyncMock(return_value={})
        )
        await loop.run_monitor_cycle(client, session, SimpleNamespace(broadcast=AsyncMock()))
        assert row.status == expected
        assert client.place_market_order.await_count == (1 if trailing else 0)

    database_case(case)
