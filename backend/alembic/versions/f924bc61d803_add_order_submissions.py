"""Persist manual order submission identities and outcomes.

Revision ID: f924bc61d803
Revises: e37b482a01c6
"""
from alembic import op
import sqlalchemy as sa

revision = "f924bc61d803"
down_revision = "e37b482a01c6"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("order_submissions",
        sa.Column("request_id", sa.String(100), primary_key=True),
        sa.Column("operation", sa.String(128), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("request_json", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("response_json", sa.JSON(), nullable=True),
        sa.Column("error_code", sa.Integer(), nullable=True),
        sa.Column("error_message", sa.String(), nullable=True),
        sa.Column("exchange_requests_json", sa.JSON(), nullable=False),
        sa.Column("exchange_response_json", sa.JSON(), nullable=True),
        sa.Column("exchange_order_id", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_order_submissions_status", "order_submissions", ["status"])


def downgrade():
    op.drop_index("ix_order_submissions_status", table_name="order_submissions")
    op.drop_table("order_submissions")
