"""Independent fixed stop-loss and take-profit switches.
Revision ID: c80396a2e147
Revises: d27a415f9c60
"""
from alembic import op
import sqlalchemy as sa

revision = "c80396a2e147"
down_revision = "d27a415f9c60"
branch_labels = None
depends_on = None


def upgrade():
    for table in ("positions", "pending_orders"):
        for name in ("stop_loss_enabled", "take_profit_enabled"):
            op.add_column(table, sa.Column(name, sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade():
    for table in ("positions", "pending_orders"):
        for name in ("take_profit_enabled", "stop_loss_enabled"):
            op.drop_column(table, name)
