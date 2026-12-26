"""encrypted two-step secrets, revisions, history of scenarios, saved layer configurations, record of the server, backups

Only adds. The secrets of two-step sign-in are closed with ATLAS_SECRET_KEYS; downgrade opens them again with the same key."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from atlas import vault

revision = '0003'
down_revision = '0002'
branch_labels = depends_on = None

JSONB = postgresql.JSONB(astext_type=sa.Text())


def _now(name='created_at'):
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False)


def _secrets(convert):
    c = op.get_bind()
    for user, secret, offered in c.execute(sa.text("select id, totp_secret, totp_offered from users where totp_secret is not null or totp_offered is not null for update")).all():
        owner = f"totp:{user}"
        c.execute(sa.text("update users set totp_secret = :s, totp_offered = :o where id = :i"), {"i": user, "s": convert(secret, owner) if secret else None, "o": convert(offered, owner) if offered else None})


def upgrade():
    for c in ('totp_secret', 'totp_offered'):
        op.alter_column('users', c, type_=sa.String(255), existing_type=sa.String(64))
    _secrets(lambda v, owner: v if vault.is_sealed(v) else vault.seal(v, owner))

    # Migration 0001 names this key, but Alembic leaves out keys with use_alter, so it was never made.
    op.execute("update datasets d set active_version_id = null where active_version_id is not null and not exists (select 1 from dataset_versions v where v.id = d.active_version_id)")
    op.create_foreign_key('fk_dataset_active_version', 'datasets', 'dataset_versions', ['active_version_id'], ['id'], ondelete='SET NULL')
    op.create_index('ix_datasets_active_version_id', 'datasets', ['active_version_id'])

    op.add_column('layers', sa.Column('min_zoom', sa.Float(), server_default='0', nullable=False))
    op.add_column('layers', sa.Column('max_zoom', sa.Float(), server_default='24', nullable=False))
    op.add_column('layers', sa.Column('revision', sa.Integer(), server_default='1', nullable=False))
    op.add_column('layers', sa.Column('updated_by', sa.UUID(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True))
    op.create_check_constraint('ck_layer_opacity', 'layers', 'opacity between 0 and 1')
    op.create_check_constraint('ck_layer_zoom', 'layers', 'min_zoom between 0 and 24 and max_zoom between 0 and 24 and min_zoom < max_zoom')
    op.create_table('layer_sets',
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), primary_key=True),
        sa.Column('workspace_id', sa.UUID(), sa.ForeignKey('workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('name', sa.String(120), nullable=False), sa.Column('description', sa.Text()), sa.Column('layers', JSONB, nullable=False),
        sa.Column('revision', sa.Integer(), server_default='1', nullable=False),
        sa.Column('created_by', sa.UUID(), sa.ForeignKey('users.id', ondelete='SET NULL')), _now(), _now('updated_at'),
        sa.UniqueConstraint('workspace_id', 'name'))
    op.create_index('ix_layer_sets_workspace_id', 'layer_sets', ['workspace_id'])
    op.create_index('ix_layer_sets_created_by', 'layer_sets', ['created_by'])

    op.add_column('scenarios', sa.Column('status', sa.String(12), server_default='draft', nullable=False))
    op.add_column('scenarios', sa.Column('revision', sa.Integer(), server_default='1', nullable=False))
    op.create_check_constraint('ck_scenario_status', 'scenarios', "status in ('draft', 'review', 'approved', 'archived')")
    op.add_column('scenario_changes', sa.Column('key', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False))
    op.add_column('scenario_changes', sa.Column('original', JSONB))
    op.add_column('scenario_changes', sa.Column('updated_by', sa.UUID(), sa.ForeignKey('users.id', ondelete='SET NULL')))
    op.add_column('scenario_changes', sa.Column('updated_at', sa.DateTime(timezone=True)))
    # Copies of one change in several versions get one key. They share the moment of creation, the operation and the target.
    op.execute("""
        with marked as (select c.id, md5(concat_ws('|', v.scenario_id, c.created_at, c.op, c.target_ref, c.category,
                 row_number() over (partition by c.version_id, c.created_at, c.op, c.target_ref, c.category order by c.name nulls first, c.id)))::uuid as key
            from scenario_changes c join scenario_versions v on v.id = c.version_id)
        update scenario_changes c set key = m.key from marked m where m.id = c.id""")
    op.execute("""update scenario_changes c set original = jsonb_build_object('name', f.name, 'kind', f.kind, 'category', f.category, 'props', f.props, 'geometry', ST_AsGeoJSON(f.geom, 15)::jsonb)
        from features f where f.id = c.target_ref""")
    op.create_unique_constraint('uq_change_key', 'scenario_changes', ['version_id', 'key'])
    op.create_table('scenario_events',
        sa.Column('id', sa.BigInteger(), autoincrement=True, primary_key=True),
        sa.Column('scenario_id', sa.UUID(), sa.ForeignKey('scenarios.id', ondelete='CASCADE'), nullable=False),
        sa.Column('version_id', sa.UUID(), sa.ForeignKey('scenario_versions.id', ondelete='CASCADE')),
        sa.Column('user_id', sa.UUID(), sa.ForeignKey('users.id', ondelete='SET NULL')),
        sa.Column('action', sa.String(20), nullable=False), sa.Column('key', sa.UUID()), sa.Column('before', JSONB), sa.Column('after', JSONB),
        sa.Column('data', JSONB, nullable=False), sa.Column('undone', sa.Boolean(), server_default=sa.text('false'), nullable=False), _now())
    op.create_index('ix_scenario_events_scenario', 'scenario_events', ['scenario_id', 'id'])
    op.create_index('ix_scenario_events_version_id', 'scenario_events', ['version_id'])
    op.create_index('ix_scenario_events_user_id', 'scenario_events', ['user_id'])

    op.create_table('system_events',
        sa.Column('id', sa.BigInteger(), autoincrement=True, primary_key=True), sa.Column('kind', sa.String(40), nullable=False),
        sa.Column('user_id', sa.UUID(), sa.ForeignKey('users.id', ondelete='CASCADE')), sa.Column('ip', sa.String(64)), sa.Column('request_id', sa.String(20)),
        sa.Column('data', JSONB, nullable=False), _now())
    op.create_index('ix_system_events_kind', 'system_events', ['kind', 'created_at'])
    op.create_index('ix_system_events_user', 'system_events', ['user_id', 'created_at'])
    op.create_table('backup_runs',
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), primary_key=True), sa.Column('status', sa.String(12), nullable=False),
        sa.Column('file_name', sa.String(200)), sa.Column('size_bytes', sa.BigInteger()), sa.Column('sha256', sa.String(64)), sa.Column('files', sa.Integer()), sa.Column('rows', sa.BigInteger()),
        sa.Column('copied', sa.Boolean()), sa.Column('error', sa.String(300)), _now('started_at'), sa.Column('finished_at', sa.DateTime(timezone=True)),
        sa.Column('checked_at', sa.DateTime(timezone=True)), sa.Column('check_ok', sa.Boolean()), sa.Column('check_detail', sa.String(300)))
    op.create_index('ix_backup_runs_started_at', 'backup_runs', ['started_at'])


def downgrade():
    for t in ('backup_runs', 'system_events', 'scenario_events', 'layer_sets'):
        op.drop_table(t)
    op.drop_constraint('uq_change_key', 'scenario_changes')
    for c in ('updated_at', 'updated_by', 'original', 'key'):
        op.drop_column('scenario_changes', c)
    op.drop_constraint('ck_scenario_status', 'scenarios')
    for c in ('revision', 'status'):
        op.drop_column('scenarios', c)
    for c in ('ck_layer_zoom', 'ck_layer_opacity'):
        op.drop_constraint(c, 'layers')
    for c in ('updated_by', 'revision', 'max_zoom', 'min_zoom'):
        op.drop_column('layers', c)
    op.drop_index('ix_datasets_active_version_id', 'datasets')
    op.drop_constraint('fk_dataset_active_version', 'datasets')
    _secrets(vault.reveal)
    for c in ('totp_secret', 'totp_offered'):
        op.alter_column('users', c, type_=sa.String(64), existing_type=sa.String(255))
