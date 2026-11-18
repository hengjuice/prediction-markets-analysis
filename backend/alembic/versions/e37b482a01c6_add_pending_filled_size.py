"""Track cumulative applied limit-order fills for partial positions.

Revision ID: e37b482a01c6
Revises: d2cfc0427a29
"""
from alembic import op
import sqlalchemy as sa

revision = "e37b482a01c6"
down_revision = "d2cfc0427a29"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("pending_orders", sa.Column("filled_size", sa.Float(), nullable=False, server_default="0"))
    op.execute("UPDATE pending_orders SET filled_size = size WHERE status = 'FILLED'")


def downgrade():
    op.drop_column("pending_orders", "filled_size")
