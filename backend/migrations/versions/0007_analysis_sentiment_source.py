"""conversation_analyses.sentiment_source (who judged sentiment: the LLM or local IndicBERT)

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-03 12:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('conversation_analyses', schema=None) as batch_op:
        batch_op.add_column(sa.Column('sentiment_source', sa.String(length=80), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('conversation_analyses', schema=None) as batch_op:
        batch_op.drop_column('sentiment_source')
