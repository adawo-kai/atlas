"""objects keep their identity through a correction, one change for one object in a scenario, checks outlive a version of drawn data. Only adds."""
import sqlalchemy as sa
from alembic import op

revision = '0005'
down_revision = '0004'
branch_labels = depends_on = None


def upgrade():
    double = op.get_bind().scalar(sa.text("select count(*) from (select 1 from scenario_changes where target_ref is not null group by version_id, target_ref having count(*) > 1) x"))
    if double:
        # Which of the two is right only a person can say, so nothing is chosen or deleted here.
        raise RuntimeError(f"{double} objects have two changes in one scenario version. Remove one of each pair in the Scenario Studio, then migrate again.")
    op.create_index('uq_change_target', 'scenario_changes', ['version_id', 'target_ref'], unique=True, postgresql_where=sa.text('target_ref is not null'))
    op.add_column('scenario_events', sa.Column('closed', sa.Boolean(), server_default=sa.text('false'), nullable=False))
    op.add_column('features', sa.Column('copied_from', sa.UUID()))
    op.create_index('ix_features_copied_from', 'features', ['copied_from'], postgresql_where=sa.text('copied_from is not null'))
    op.add_column('quality_reports', sa.Column('version_number', sa.Integer()))
    op.execute("update quality_reports r set version_number = v.number from dataset_versions v where v.id = r.version_id")
    op.alter_column('quality_reports', 'version_id', nullable=True)
    op.drop_constraint('quality_reports_version_id_fkey', 'quality_reports', type_='foreignkey')
    op.create_foreign_key('quality_reports_version_id_fkey', 'quality_reports', 'dataset_versions', ['version_id'], ['id'], ondelete='SET NULL')


def downgrade():
    op.drop_constraint('quality_reports_version_id_fkey', 'quality_reports', type_='foreignkey')
    op.execute("delete from quality_reports where version_id is null")
    op.alter_column('quality_reports', 'version_id', nullable=False)
    op.create_foreign_key('quality_reports_version_id_fkey', 'quality_reports', 'dataset_versions', ['version_id'], ['id'], ondelete='CASCADE')
    op.drop_column('quality_reports', 'version_number')
    op.drop_index('ix_features_copied_from', 'features')
    op.drop_column('features', 'copied_from')
    op.drop_column('scenario_events', 'closed')
    op.drop_index('uq_change_target', 'scenario_changes')
