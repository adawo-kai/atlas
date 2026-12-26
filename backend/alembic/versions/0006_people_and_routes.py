"""two more kinds of objects: cells of a population grid and lines of public transport. Only widens a check."""
from alembic import op

revision = '0006'
down_revision = '0005'
branch_labels = depends_on = None
OLD = "'building', 'road', 'path', 'park', 'green', 'water', 'landuse', 'school', 'healthcare', 'public_facility', 'transit_stop', 'public_space', 'boundary', 'tree', 'custom'"


def _check(values):
    op.drop_constraint('ck_feature_category', 'features', type_='check')
    op.create_check_constraint('ck_feature_category', 'features', f'category in ({values})')


def upgrade():
    _check(OLD + ", 'population', 'transit_route'")


def downgrade():
    # Fails, and changes nothing, while such objects exist: deleting data is left to a person.
    _check(OLD)
