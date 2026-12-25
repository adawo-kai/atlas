from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from .config import settings


@lru_cache
def engine():
    return create_engine(
        settings().database_url.get_secret_value(),
        pool_size=10,
        max_overflow=10,
        pool_pre_ping=True,
        connect_args={"options": "-c statement_timeout=30000 -c timezone=UTC"},
    )


@lru_cache
def _factory():
    return sessionmaker(engine(), expire_on_commit=False)


def new_session() -> Session:
    return _factory()()


@contextmanager
def session_scope(timeout_s: int | None = None):
    """A transaction that commits on success and rolls back on any error."""
    s = new_session()
    try:
        if timeout_s:
            s.execute(text("select set_config('statement_timeout', :t, true)"), {"t": str(timeout_s * 1000)})
        yield s
        s.commit()
    except BaseException:
        s.rollback()
        raise
    finally:
        s.close()
