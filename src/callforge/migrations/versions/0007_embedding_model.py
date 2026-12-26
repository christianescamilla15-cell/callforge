"""which model made each knowledge vector

Vectors made by two embedding models don't compare, and nothing in the row said
which one made it. Rows that already have a vector stay with NULL here: the store
reads that as «unknown model» and computes them again.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-26
"""
import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("knowledge_documents", schema=None) as batch_op:
        batch_op.add_column(sa.Column("embedding_model", sa.String(length=128), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("knowledge_documents", schema=None) as batch_op:
        batch_op.drop_column("embedding_model")
