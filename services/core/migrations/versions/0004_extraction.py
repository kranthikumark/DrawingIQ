"""sheet extraction status

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-15 00:40:00
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy import Text
from sqlalchemy.dialects import postgresql

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=Text()), 'postgresql')


def upgrade() -> None:
    with op.batch_alter_table('projects', schema=None) as batch_op:
        batch_op.add_column(sa.Column('extract_status', sa.String(length=20), server_default='idle', nullable=False))
        batch_op.add_column(sa.Column('extract_report', JSON, nullable=True))
    with op.batch_alter_table('sheets', schema=None) as batch_op:
        batch_op.add_column(sa.Column('extract_stats', JSON, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('sheets', schema=None) as batch_op:
        batch_op.drop_column('extract_stats')
    with op.batch_alter_table('projects', schema=None) as batch_op:
        batch_op.drop_column('extract_report')
        batch_op.drop_column('extract_status')
