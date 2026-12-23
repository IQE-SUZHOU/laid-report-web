"""replace jenkins and pipeline with project

Revision ID: b7c2e4f1a9d3
Revises: 9a1c4e7b2f55
Create Date: 2026-12-23 10:00:00.000000
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b7c2e4f1a9d3'
down_revision: Union[str, Sequence[str], None] = '9a1c4e7b2f55'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _split_project(project: str) -> tuple[str, str]:
    jenkins, separator, pipeline = project.partition('/')
    if not separator:
        return project, ''
    return jenkins, pipeline


def upgrade() -> None:
    with op.batch_alter_table('reports', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                'project',
                sa.String(length=200),
                nullable=False,
                server_default='',
            )
        )
    with op.batch_alter_table('email_deliveries', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                'project',
                sa.String(length=200),
                nullable=False,
                server_default='',
            )
        )

    conn = op.get_bind()
    rows = conn.execute(
        sa.text(
            'SELECT id, jenkins, pipeline, report_type, build_id, branch, search_text '
            'FROM reports ORDER BY id'
        )
    ).mappings()
    seen: set[tuple[str, str, str, str]] = set()
    for row in rows:
        old_parts = [part for part in (row['jenkins'], row['pipeline']) if part]
        base = '/'.join(old_parts) or 'default'
        candidate = base[:200]
        suffix = 1
        identity = (candidate, row['report_type'], row['build_id'], row['branch'])
        while identity in seen:
            suffix += 1
            suffix_text = f'-{suffix}'
            candidate = f"{base[: 200 - len(suffix_text)]}{suffix_text}"
            identity = (candidate, row['report_type'], row['build_id'], row['branch'])
        seen.add(identity)

        search_text = row['search_text'] or ''
        old_prefix = ' '.join(old_parts)
        rest = search_text
        if old_prefix and search_text.startswith(old_prefix):
            rest = search_text[len(old_prefix):].lstrip()
        new_search_text = f'{candidate} {rest}'.strip() if rest else candidate
        conn.execute(
            sa.text(
                'UPDATE reports SET project = :project, search_text = :search_text '
                'WHERE id = :id'
            ),
            {
                'project': candidate,
                'search_text': new_search_text,
                'id': row['id'],
            },
        )

    conn.execute(
        sa.text(
            'UPDATE email_deliveries SET project = COALESCE('
            '(SELECT project FROM reports WHERE reports.id = email_deliveries.report_ref), '
            "''"
            ')'
        )
    )

    with op.batch_alter_table('reports', schema=None) as batch_op:
        batch_op.drop_constraint('uq_reports_identity', type_='unique')
        batch_op.create_unique_constraint(
            'uq_reports_identity',
            ['project', 'report_type', 'build_id', 'branch'],
        )
        batch_op.alter_column('project', server_default=None)
    with op.batch_alter_table('reports', schema=None) as batch_op:
        batch_op.drop_column('jenkins')
        batch_op.drop_column('pipeline')

    with op.batch_alter_table('email_deliveries', schema=None) as batch_op:
        batch_op.drop_column('jenkins')
        batch_op.drop_column('pipeline')


def downgrade() -> None:
    with op.batch_alter_table('reports', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                'jenkins',
                sa.String(length=200),
                nullable=False,
                server_default='',
            )
        )
        batch_op.add_column(
            sa.Column(
                'pipeline',
                sa.String(length=200),
                nullable=False,
                server_default='',
            )
        )
    with op.batch_alter_table('email_deliveries', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                'jenkins',
                sa.String(length=200),
                nullable=False,
                server_default='',
            )
        )
        batch_op.add_column(
            sa.Column(
                'pipeline',
                sa.String(length=200),
                nullable=False,
                server_default='',
            )
        )

    conn = op.get_bind()
    rows = conn.execute(
        sa.text('SELECT id, project FROM reports ORDER BY id')
    ).mappings()
    projects: dict[int, str] = {}
    for row in rows:
        projects[row['id']] = row['project'] or ''
        jenkins, pipeline = _split_project(row['project'] or '')
        conn.execute(
            sa.text(
                'UPDATE reports SET jenkins = :jenkins, pipeline = :pipeline '
                'WHERE id = :id'
            ),
            {'jenkins': jenkins[:200], 'pipeline': pipeline[:200], 'id': row['id']},
        )

    deliveries = conn.execute(
        sa.text('SELECT id, report_ref, project FROM email_deliveries')
    ).mappings()
    for row in deliveries:
        project = projects.get(row['report_ref'], row['project'] or '')
        jenkins, pipeline = _split_project(project)
        conn.execute(
            sa.text(
                'UPDATE email_deliveries SET jenkins = :jenkins, pipeline = :pipeline '
                'WHERE id = :id'
            ),
            {'jenkins': jenkins[:200], 'pipeline': pipeline[:200], 'id': row['id']},
        )

    with op.batch_alter_table('reports', schema=None) as batch_op:
        batch_op.drop_constraint('uq_reports_identity', type_='unique')
        batch_op.create_unique_constraint(
            'uq_reports_identity',
            ['jenkins', 'pipeline', 'report_type', 'build_id', 'branch'],
        )
        batch_op.alter_column('jenkins', server_default=None)
        batch_op.alter_column('pipeline', server_default=None)
    with op.batch_alter_table('reports', schema=None) as batch_op:
        batch_op.drop_column('project')

    with op.batch_alter_table('email_deliveries', schema=None) as batch_op:
        batch_op.drop_column('project')
