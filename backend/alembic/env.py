from sqlalchemy import create_engine

from alembic import context
from atlas.config import settings
from atlas.models import Base


def include_object(obj, name, type_, reflected, compare_to):
    # Tables that belong to PostGIS are not ours to manage.
    return not (type_ == "table" and reflected and compare_to is None and name in {"spatial_ref_sys"})


url = context.get_x_argument(as_dictionary=True).get("url") or settings().database_url.get_secret_value()
with create_engine(url).connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata, include_object=include_object, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()
