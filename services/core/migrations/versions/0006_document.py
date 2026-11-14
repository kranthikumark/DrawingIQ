"""project document status

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-15 14:00:00
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy import Text
from sqlalchemy.dialects import postgresql

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=Text()), 'postgresql')


def upgrade() -> None:
    with op.batch_alter_table('projects', schema=None) as batch_op:
        batch_op.add_column(sa.Column('document_status', sa.String(length=20), server_default='idle', nullable=False))
        batch_op.add_column(sa.Column('document_report', JSON, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('projects', schema=None) as batch_op:
        batch_op.drop_column('document_report')
        batch_op.drop_column('document_status')
