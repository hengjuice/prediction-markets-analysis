"""add position close_by

Revision ID: d2cfc0427a29
Revises: 0af136e6a725
Create Date: 2026-09-16 00:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd2cfc0427a29'
down_revision: Union[str, Sequence[str], None] = '0af136e6a725'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('positions', sa.Column('close_by', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('positions', 'close_by')
