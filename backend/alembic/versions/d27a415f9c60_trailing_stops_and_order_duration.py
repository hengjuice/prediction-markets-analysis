"""Trailing stop state and exchange order duration.
Revision ID: d27a415f9c60
Revises: b61f38a42d09
"""
from alembic import op
import sqlalchemy as sa
revision='d27a415f9c60'
down_revision='b61f38a42d09'
branch_labels=None
depends_on=None
def upgrade():
    op.add_column('positions',sa.Column('trailing_stop',sa.Float(),nullable=True))
    op.add_column('positions',sa.Column('trailing_high_water',sa.Float(),nullable=True))
    op.add_column('pending_orders',sa.Column('trailing_stop',sa.Float(),nullable=True))
    op.add_column('pending_orders',sa.Column('time_in_force',sa.String(),nullable=False,server_default='GTC'))
    op.add_column('pending_orders',sa.Column('expiration',sa.Integer(),nullable=True))
def downgrade():
    for name in ['expiration','time_in_force','trailing_stop']:op.drop_column('pending_orders',name)
    for name in ['trailing_high_water','trailing_stop']:op.drop_column('positions',name)
