"""remove ingest key from report versions

Revision ID: 9f3c2a1b7d4e
Revises: d84bbed93dc2
Create Date: 2026-12-18 12:30:00.000000
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '9f3c2a1b7d4e'
down_revision: Union[str, Sequence[str], None] = 'd84bbed93dc2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('report_versions', schema=None) as batch_op:
        batch_op.drop_constraint('uq_report_versions_ingest_key', type_='unique')
        batch_op.drop_column('ingest_key')


def downgrade() -> None:
    with op.batch_alter_table('report_versions', schema=None) as batch_op:
        batch_op.add_column(sa.Column('ingest_key', sa.String(length=200), nullable=True))
        batch_op.create_unique_constraint(
            'uq_report_versions_ingest_key', ['report_id', 'ingest_key']
        )
