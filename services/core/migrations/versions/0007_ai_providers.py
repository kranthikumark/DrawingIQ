"""AI provider settings

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-15 18:00:00
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy import Text
from sqlalchemy.dialects import postgresql

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=Text()), 'postgresql')


def upgrade() -> None:
    op.create_table(
        'ai_providers',
        sa.Column('provider', sa.String(length=40), primary_key=True),
        sa.Column('enabled', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('is_default', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('model', sa.String(length=200), nullable=True),
        sa.Column('base_url', sa.String(length=500), nullable=True),
        sa.Column('options', JSON, nullable=False),
        sa.Column('api_key_enc', sa.Text(), nullable=True),
        sa.Column('key_hint', sa.String(length=12), nullable=True),
        sa.Column('status', sa.String(length=20), nullable=False, server_default='untested'),
        sa.Column('status_detail', sa.Text(), nullable=True),
        sa.Column('models_available', JSON, nullable=False),
        sa.Column('checked_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        'app_settings',
        sa.Column('key', sa.String(length=80), primary_key=True),
        sa.Column('value', JSON, nullable=False),
    )


def downgrade() -> None:
    op.drop_table('app_settings')
    op.drop_table('ai_providers')
