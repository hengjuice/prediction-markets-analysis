"""Preserve automatic exit identities across monitor cycles.

Revision ID: 8cd2e05f719a
Revises: f924bc61d803
"""
from alembic import op
import sqlalchemy as sa

revision = "8cd2e05f719a"
down_revision = "f924bc61d803"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("positions", sa.Column("exit_request_id", sa.String(100), nullable=True))


def downgrade():
    op.drop_column("positions", "exit_request_id")
