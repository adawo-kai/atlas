"""reports of data quality, corrected versions of datasets. Only adds."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = '0004'
down_revision = '0003'
branch_labels = depends_on = None

JSONB = postgresql.JSONB(astext_type=sa.Text())


def upgrade():
    op.add_column('dataset_versions', sa.Column('made_from', sa.UUID(), sa.ForeignKey('dataset_versions.id', ondelete='SET NULL')))
    op.add_column('dataset_versions', sa.Column('corrections', JSONB))
    op.create_index('ix_dataset_versions_made_from', 'dataset_versions', ['made_from'])
    op.create_table('quality_reports',
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), primary_key=True),
        sa.Column('workspace_id', sa.UUID(), sa.ForeignKey('workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('dataset_id', sa.UUID(), sa.ForeignKey('datasets.id', ondelete='CASCADE'), nullable=False),
        sa.Column('version_id', sa.UUID(), sa.ForeignKey('dataset_versions.id', ondelete='CASCADE'), nullable=False),
        sa.Column('job_id', sa.UUID(), sa.ForeignKey('jobs.id', ondelete='SET NULL')),
        sa.Column('status', sa.String(12), nullable=False), sa.Column('rules', sa.String(12)),
        sa.Column('objects', sa.Integer()), sa.Column('clean', sa.Integer()), sa.Column('errors', sa.Integer()), sa.Column('warnings', sa.Integer()),
        sa.Column('summary', JSONB), sa.Column('error', sa.Text()),
        sa.Column('created_by', sa.UUID(), sa.ForeignKey('users.id', ondelete='SET NULL')),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False), sa.Column('finished_at', sa.DateTime(timezone=True)))
    op.create_index('ix_quality_dataset', 'quality_reports', ['dataset_id', 'created_at'])
    for c in ('workspace_id', 'version_id', 'job_id', 'created_by'):
        op.create_index(f'ix_quality_reports_{c}', 'quality_reports', [c])
    op.create_table('quality_issues',
        sa.Column('id', sa.BigInteger(), autoincrement=True, primary_key=True),
        sa.Column('report_id', sa.UUID(), sa.ForeignKey('quality_reports.id', ondelete='CASCADE'), nullable=False),
        sa.Column('code', sa.String(40), nullable=False), sa.Column('feature_id', sa.UUID(), sa.ForeignKey('features.id', ondelete='CASCADE')), sa.Column('detail', sa.String(300)))
    op.create_index('ix_quality_issues_report', 'quality_issues', ['report_id', 'code', 'id'])
    op.create_index('ix_quality_issues_feature_id', 'quality_issues', ['feature_id'])


def downgrade():
    op.drop_table('quality_issues')
    op.drop_table('quality_reports')
    op.drop_index('ix_dataset_versions_made_from', 'dataset_versions')
    for c in ('corrections', 'made_from'):
        op.drop_column('dataset_versions', c)
