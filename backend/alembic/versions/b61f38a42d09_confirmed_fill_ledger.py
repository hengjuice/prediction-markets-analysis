"""Confirmed fills, resumable sync, and accounting provenance.

Revision ID: b61f38a42d09
Revises: 8cd2e05f719a
"""
from alembic import op
import sqlalchemy as sa

revision="b61f38a42d09"
down_revision="8cd2e05f719a"
branch_labels=None
depends_on=None


def upgrade():
    op.create_table("execution_fills",
        sa.Column("fill_key",sa.String(64),primary_key=True),
        sa.Column("account_key",sa.String(64),nullable=False),
        sa.Column("trade_id",sa.String(),nullable=False),
        sa.Column("order_id",sa.String(),nullable=False),
        sa.Column("token_id",sa.String(),nullable=False),
        sa.Column("condition_id",sa.String(),nullable=True),
        sa.Column("side",sa.String(),nullable=False),
        sa.Column("role",sa.String(),nullable=False),
        sa.Column("size",sa.String(),nullable=False),
        sa.Column("price",sa.String(),nullable=False),
        sa.Column("fee",sa.String(),nullable=True),
        sa.Column("fee_source",sa.String(),nullable=True),
        sa.Column("outcome",sa.String(),nullable=True),
        sa.Column("matched_at",sa.DateTime(timezone=True),nullable=False),
        sa.Column("raw_json",sa.JSON(),nullable=False),
        sa.Column("observed_at",sa.DateTime(timezone=True),nullable=False),
    )
    op.create_index("ix_execution_fills_account_key","execution_fills",["account_key"])
    op.create_index("ix_execution_fills_order_id","execution_fills",["order_id"])
    op.create_index("ix_execution_fills_token_id","execution_fills",["token_id"])
    op.create_table("fill_sync_states",
        sa.Column("account_key",sa.String(64),primary_key=True),
        sa.Column("status",sa.String(),nullable=False),
        sa.Column("next_cursor",sa.String(),nullable=True),
        sa.Column("seen_cursors_json",sa.JSON(),nullable=False),
        sa.Column("maker_identities_json",sa.JSON(),nullable=False),
        sa.Column("last_complete_at",sa.DateTime(timezone=True),nullable=True),
        sa.Column("last_attempt_at",sa.DateTime(timezone=True),nullable=True),
        sa.Column("error",sa.String(),nullable=True),
        sa.Column("skipped_count",sa.Integer(),nullable=False),
        sa.Column("page_count",sa.Integer(),nullable=False),
    )
    op.create_table("execution_market_metadata",
        sa.Column("cache_key",sa.String(64),primary_key=True),
        sa.Column("account_key",sa.String(64),nullable=False),
        sa.Column("condition_id",sa.String(),nullable=False),
        sa.Column("data_json",sa.JSON(),nullable=False),
        sa.Column("checked_at",sa.DateTime(timezone=True),nullable=False),
    )
    op.add_column("positions",sa.Column("entry_price_source",sa.String(),nullable=False,server_default="estimate"))
    op.add_column("positions",sa.Column("exit_price_source",sa.String(),nullable=True))
    op.add_column("positions",sa.Column("entry_fee_basis",sa.Float(),nullable=True))
    op.add_column("pending_orders",sa.Column("confirmed_size",sa.Float(),nullable=False,server_default="0"))
    op.add_column("pending_orders",sa.Column("average_fill_price",sa.Float(),nullable=True))
    op.add_column("pending_orders",sa.Column("confirmed_fees",sa.Float(),nullable=True))


def downgrade():
    for column in ("confirmed_fees","average_fill_price","confirmed_size"):
        op.drop_column("pending_orders",column)
    for column in ("entry_fee_basis","exit_price_source","entry_price_source"):
        op.drop_column("positions",column)
    op.drop_table("execution_market_metadata")
    op.drop_table("fill_sync_states")
    op.drop_table("execution_fills")
