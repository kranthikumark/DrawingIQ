"""legend symbols and status

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-14 22:10:00
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy import Text
from sqlalchemy.dialects import postgresql

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=Text()), 'postgresql')


def upgrade() -> None:
    with op.batch_alter_table('projects', schema=None) as batch_op:
        batch_op.add_column(sa.Column('legend_status', sa.String(length=20), server_default='idle', nullable=False))
        batch_op.add_column(sa.Column('legend_report', JSON, nullable=True))

    op.create_table(
        'symbol_classes',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('project_id', sa.Uuid(), nullable=False),
        sa.Column('sheet_id', sa.Uuid(), nullable=True),
        sa.Column('name', sa.String(length=300), nullable=False),
        sa.Column('legend_text', sa.String(length=300), nullable=False),
        sa.Column('section', sa.String(length=200), nullable=True),
        sa.Column('category', sa.String(length=60), nullable=True),
        sa.Column('pack_name', sa.String(length=300), nullable=True),
        sa.Column('bbox', JSON, nullable=False),
        sa.Column('signature', JSON, nullable=False),
        sa.Column('tags', JSON, nullable=False),
        sa.Column('order_no', sa.Integer(), nullable=False),
        sa.Column('state', sa.Enum('proposed', 'confirmed', 'rejected', name='symbolstate', native_enum=False), nullable=False),
        sa.Column('producer', sa.String(length=100), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['sheet_id'], ['sheets.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_symbol_classes_project_id', 'symbol_classes', ['project_id'])


def downgrade() -> None:
    op.drop_index('ix_symbol_classes_project_id', table_name='symbol_classes')
    op.drop_table('symbol_classes')
    with op.batch_alter_table('projects', schema=None) as batch_op:
        batch_op.drop_column('legend_report')
        batch_op.drop_column('legend_status')
