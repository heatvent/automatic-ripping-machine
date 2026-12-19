"""Add official_runtime (minutes) to job

Revision ID: a7d3c2e19f40
Revises: c8f4e1a90b21
Create Date: 2026-12-19

Main Feature title pick stores the OMDb/TMDb runtime here so the Home
picker can show which title matches it. Idempotent: skips the column when
it already exists.
"""
import sqlalchemy as sa
from alembic import op


revision = 'a7d3c2e19f40'
down_revision = 'c8f4e1a90b21'
branch_labels = None
depends_on = None


def _job_columns():
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table('job'):
        return None
    return {column['name'] for column in inspector.get_columns('job')}


def upgrade():
    columns = _job_columns()
    if columns is None or 'official_runtime' in columns:
        return
    with op.batch_alter_table('job', schema=None) as batch_op:
        batch_op.add_column(sa.Column('official_runtime', sa.Integer(), nullable=True))


def downgrade():
    columns = _job_columns()
    if columns is None or 'official_runtime' not in columns:
        return
    with op.batch_alter_table('job', schema=None) as batch_op:
        batch_op.drop_column('official_runtime')
