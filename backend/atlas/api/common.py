"""Pieces shared by the route modules."""
from datetime import datetime
from typing import Annotated

from fastapi import Query
from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints
from sqlalchemy import func, select

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)]


def _email(v: str) -> str:
    v = v.strip().lower()
    local, _, domain = v.partition("@")
    if not local or "." not in domain or domain.startswith(".") or domain.endswith(".") or any(c.isspace() or ord(c) < 32 for c in v) or v.count("@") != 1:
        raise ValueError("not a valid email address")
    return v


def _url(v: str | None) -> str | None:
    if not v:
        return None
    if not v.startswith(("https://", "http://")) or any(c.isspace() for c in v):
        raise ValueError("must start with https:// or http://")
    return v


Email = Annotated[str, StringConstraints(max_length=254), AfterValidator(_email)]
Url = Annotated[str | None, AfterValidator(_url)]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0, le=1_000_000)]


class Body(BaseModel):
    """Unknown fields are an error: a mistyped name must not be ignored silently."""
    model_config = ConfigDict(extra="forbid")


def iso(v: datetime | None) -> str | None:
    return v.isoformat() if v else None


def page(db, query, limit: int, offset: int, show) -> dict:
    """The one shape of every list: {items, total, limit, offset}."""
    total = db.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
    return {"items": [show(r) for r in db.execute(query.limit(limit).offset(offset)).all()], "total": total, "limit": limit, "offset": offset}


def patch(obj, body: BaseModel) -> list[str]:
    """Write only the fields the client sent. Returns their names."""
    values = body.model_dump(exclude_unset=True)
    for k, v in values.items():
        setattr(obj, k, v)
    return list(values)
