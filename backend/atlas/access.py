"""Who may do what. Every workspace route goes through workspace_ctx(), every organization route through org_ctx()."""
import asyncio
import ipaddress
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated
from weakref import WeakKeyDictionary

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .db import new_session
from .errors import AtlasError, forbidden, not_found
from .models import (
    AuditLog,
    Membership,
    Organization,
    User,
    UserSession,
    Workspace,
    WorkspaceMember,
)
from .security import token_hash

COOKIE = "atlas_session"
_ALL = {"owner", "admin", "planner", "analyst", "editor", "viewer"}
_STAFF = _ALL - {"viewer"}
PERMISSIONS = {
    "view": _ALL,
    "comment": _STAFF,
    "analysis.run": _STAFF,
    "ai.use": _STAFF,
    "report.write": _STAFF,
    "map.edit": {"owner", "admin", "planner", "editor"},
    "data.edit": {"owner", "admin", "planner", "editor"},
    "scenario.edit": {"owner", "admin", "planner", "editor"},
    "scenario.approve": {"owner", "admin", "planner"},
    "workspace.create": {"owner", "admin", "planner"},
    "workspace.manage": {"owner", "admin"},
    "members.manage": {"owner", "admin"},
    "audit.view": {"owner", "admin"},
    "org.manage": {"owner"},
}


def permissions_of(role: str) -> list[str]:
    return sorted(p for p, roles in PERMISSIONS.items() if role in roles)


# A request that waits for a connection must not hold a thread meanwhile: with all threads waiting, the requests that already have a connection
# could never finish. So the wait is here, on the event loop, and there are fewer places than connections in the pool of db.py.
PLACES = 16
_places: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = WeakKeyDictionary()


async def _place():
    async with _places.setdefault(asyncio.get_running_loop(), asyncio.Semaphore(PLACES)):
        yield


def get_db(_: Annotated[None, Depends(_place, scope="function")]):
    s = new_session()
    try:
        yield s
        s.commit()
    except BaseException:
        s.rollback()
        raise
    finally:
        s.close()


# scope="function": the commit happens before the response is sent, so a client that acts on it finds the data.
DB = Annotated[Session, Depends(get_db, scope="function")]


def client_ip(request: Request) -> str:
    peer = request.client.host if request.client else "unknown"
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded and peer in settings().trusted_proxies:
        peer = forwarded.split(",")[-1].strip()[:64]
    try:
        address = ipaddress.ip_address(peer)
    except ValueError:
        return peer
    # One subscriber has a whole /64 of IPv6 addresses.
    return str(ipaddress.ip_network((address, 64), strict=False)) if address.version == 6 else peer


def optional_user(request: Request, db: DB) -> User | None:
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    return db.scalar(select(User).join(UserSession).where(UserSession.token_hash == token_hash(token), UserSession.expires_at > datetime.now(UTC)))


def current_user(user: Annotated[User | None, Depends(optional_user)]) -> User:
    if not user:
        raise AtlasError("unauthenticated", "Sign in to continue", 401)
    return user


CurrentUser = Annotated[User, Depends(current_user)]


@dataclass
class Ctx:
    db: Session
    user: User
    org: Organization
    role: str
    workspace: Workspace | None = None
    locale: str = "en"

    def can(self, permission: str) -> bool:
        return self.role in PERMISSIONS[permission]

    def need(self, permission: str) -> None:
        if not self.can(permission):
            raise forbidden()

    def audit(self, action: str, subject=None, **data) -> None:
        self.db.add(AuditLog(
            org_id=self.org.id, workspace_id=self.workspace.id if self.workspace else None, user_id=self.user.id, action=action,
            subject_type=type(subject).__name__.lower() if subject is not None else None,
            subject_id=str(subject.id) if subject is not None else None, data=data))

    def get(self, model, object_id: uuid.UUID, what: str | None = None):
        """Load an object of this workspace; anything from elsewhere is reported as missing."""
        obj = self.db.get(model, object_id)
        if obj is None or obj.workspace_id != self.workspace.id:
            raise not_found(what or model.__name__)
        return obj


def request_locale(request: Request, user: User | None = None) -> str:
    wanted = request.headers.get("x-atlas-locale") or (user.locale if user else None) or "en"
    return "ru" if wanted.lower().startswith("ru") else "en"


def org_ctx(permission: str = "view"):
    def dep(org_id: uuid.UUID, request: Request, db: DB, user: CurrentUser) -> Ctx:
        row = db.execute(select(Organization, Membership.role).join(Membership).where(Organization.id == org_id, Membership.user_id == user.id)).first()
        if not row:
            raise not_found("Organization")
        ctx = Ctx(db, user, row[0], row[1], None, request_locale(request, user))
        ctx.need(permission)
        return ctx
    return dep


def load_workspace(db: Session, user: User, workspace_id: uuid.UUID) -> tuple[Workspace, Organization, str]:
    row = db.execute(
        select(Workspace, Organization, Membership.role, WorkspaceMember.role)
        .join(Organization, Organization.id == Workspace.org_id)
        .join(Membership, (Membership.org_id == Organization.id) & (Membership.user_id == user.id))
        .outerjoin(WorkspaceMember, (WorkspaceMember.workspace_id == Workspace.id) & (WorkspaceMember.user_id == user.id))
        .where(Workspace.id == workspace_id)).first()
    if not row:
        raise not_found("Workspace")
    ws, org, org_role, ws_role = row
    if org_role in ("owner", "admin"):
        return ws, org, org_role
    if ws.visibility == "restricted" and ws_role is None:
        raise not_found("Workspace")
    return ws, org, ws_role or org_role


def workspace_ctx(permission: str = "view"):
    def dep(workspace_id: uuid.UUID, request: Request, db: DB, user: CurrentUser) -> Ctx:
        ws, org, role = load_workspace(db, user, workspace_id)
        ctx = Ctx(db, user, org, role, ws, request_locale(request, user))
        ctx.need(permission)
        return ctx
    return dep


def WS(permission: str = "view"):
    return Annotated[Ctx, Depends(workspace_ctx(permission))]


def ORG(permission: str = "view"):
    return Annotated[Ctx, Depends(org_ctx(permission))]
