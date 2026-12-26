"""Pieces shared by the route modules."""
from datetime import datetime
from typing import Annotated, Any

from fastapi import Query
from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints
from sqlalchemy import func, select

from ..errors import AtlasError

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


class Patch(Body):
    """An edit. `was` holds the values the person saw when the form was opened. With it an edit writes only what the person changed,
    and stops when somebody else has changed the same field meanwhile, instead of silently replacing their work."""
    was: dict[str, Any] | None = None


def merge(values: dict, was: dict, now: dict) -> dict:
    """The values to write. An empty text and nothing are the same."""
    changed = {k: v for k, v in values.items() if k not in was or (v or None) != (was[k] or None)}
    taken = {k: now[k] for k, v in changed.items() if k in was and (now[k] or None) not in (was[k] or None, v or None)}
    if taken:
        raise AtlasError("changed_elsewhere", "Somebody else has changed this meanwhile", 409, {"now": taken})
    return changed


def edits(db, obj, body: Patch) -> dict:
    """What an edit writes into the object. The object is read again and locked first."""
    values = body.model_dump(exclude_unset=True, exclude={"was"})
    if body.was is None:
        return values
    db.refresh(obj, with_for_update=True)
    return merge(values, body.was, {k: getattr(obj, k) for k in values})
