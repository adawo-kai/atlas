from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from .config import settings


@lru_cache
def engine():
    return create_engine(
        settings().database_url.get_secret_value(),
        pool_size=10 if settings().env != "test" else 4,  # tests run in many processes beside the working program and must not take all connections
        max_overflow=10 if settings().env != "test" else 13,
        pool_pre_ping=True,
        pool_timeout=10,
        hide_parameters=True,  # an error in the log must not carry addresses or password hashes
        connect_args={"options": "-c statement_timeout=30000 -c timezone=UTC"},
    )


@lru_cache
def counters():
    """A small pool of its own for rate limits. They are counted while the request already holds a connection: from one shared
    pool, many requests at once would each hold one and wait for a second for ever."""
    return create_engine(settings().database_url.get_secret_value(), pool_size=4 if settings().env != "test" else 1, max_overflow=2, pool_pre_ping=True, pool_timeout=10, hide_parameters=True,
                         connect_args={"options": "-c statement_timeout=5000 -c timezone=UTC"})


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
