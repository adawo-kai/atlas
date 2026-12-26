import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter
from pydantic import Field, StringConstraints
from sqlalchemy import delete, func, select, text

from .. import backup, ratelimit, storage
from ..access import DB, ORG, Ctx, CurrentUser
from ..config import settings
from ..errors import AtlasError, forbidden, not_found
from ..models import AIUsage, AuditLog, Dataset, DatasetVersion, Invitation, Job, Membership, Organization, SystemEvent, User, Workspace, WorkspaceMember
from ..security import new_token, token_hash
from .common import Body, Email, Limit, Name, Offset, Patch, edits, iso, page

router = APIRouter(tags=["organizations"])
Role = Literal["admin", "planner", "analyst", "editor", "viewer"]
INVITATION_DAYS = 7


class NewOrganization(Body):
    name: Name
    default_locale: Literal["en", "ru"] = "en"


class OrganizationPatch(Patch):
    name: Name | None = None
    default_locale: Literal["en", "ru"] | None = None
    retention_days: Annotated[int, Field(ge=30, le=3650)] | None = None


class RolePatch(Body):
    role: Literal["owner", "admin", "planner", "analyst", "editor", "viewer"]


class NewInvitation(Body):
    email: Email
    role: Role = "analyst"


class Confirm(Body):
    name: Annotated[str, StringConstraints(max_length=120)]


def _show(o: Organization, role: str) -> dict:
    return {"id": str(o.id), "name": o.name, "default_locale": o.default_locale, "retention_days": o.retention_days, "role": role, "created_at": iso(o.created_at)}


@router.post("/organizations", status_code=201)
def create(body: NewOrganization, db: DB, user: CurrentUser):
    if db.scalar(select(func.count()).select_from(Membership).where(Membership.user_id == user.id, Membership.role == "owner")) >= 20:
        raise AtlasError("too_many", "One person can own at most 20 organizations", 422)
    org = Organization(**body.model_dump())
    db.add(org)
    db.flush()
    db.add(Membership(org_id=org.id, user_id=user.id, role="owner"))
    Ctx(db, user, org, "owner").audit("organization.created", org, name=org.name)
    db.flush()
    return _show(org, "owner")


@router.get("/organizations/{org_id}")
def read(ctx: ORG()):
    return _show(ctx.org, ctx.role)


@router.patch("/organizations/{org_id}")
def update(body: OrganizationPatch, ctx: ORG("org.manage")):
    changed = {k: v for k, v in edits(ctx.db, ctx.org, body).items() if v is not None}
    for k, v in changed.items():
        setattr(ctx.org, k, v)
    ctx.audit("organization.updated", ctx.org, fields=list(changed))
    ctx.db.flush()
    return _show(ctx.org, ctx.role)


@router.post("/organizations/{org_id}/delete", status_code=204)
def remove(body: Confirm, ctx: ORG("org.manage")):
    """Deletes the organization with everything in it. The name must be repeated."""
    if body.name != ctx.org.name:
        raise AtlasError("confirmation_wrong", "The name does not match", 422)
    keys = [p["file_key"] for p in ctx.db.scalars(select(Job.payload).where(Job.org_id == ctx.org.id)) if p.get("file_key")]
    ctx.db.execute(text("set local statement_timeout = 120000"))
    ctx.db.delete(ctx.org)
    ctx.db.flush()
    for k in keys:
        storage.delete(k)


# ——— members
@router.get("/organizations/{org_id}/members")
def members(ctx: ORG()):
    rows = ctx.db.execute(select(Membership, User).join(User, User.id == Membership.user_id).where(Membership.org_id == ctx.org.id).order_by(User.name)).all()
    return {"items": [{"user_id": str(u.id), "name": u.name, "email": u.email if ctx.can("members.manage") or u.id == ctx.user.id else None, "role": m.role, "two_step": u.totp_secret is not None if ctx.can("members.manage") else None, "since": iso(m.created_at), "you": u.id == ctx.user.id} for m, u in rows]}


def _member(ctx: Ctx, user_id: uuid.UUID) -> Membership:
    # The rows of all owners are locked, so two requests at once cannot remove the last two owners.
    ctx.db.scalars(select(Membership).where(Membership.org_id == ctx.org.id, Membership.role == "owner").with_for_update()).all()
    m = ctx.db.scalar(select(Membership).where(Membership.org_id == ctx.org.id, Membership.user_id == user_id))
    if not m:
        raise not_found("Member")
    return m


def _keep_an_owner(ctx: Ctx, m: Membership) -> None:
    if m.role == "owner" and ctx.db.scalar(select(func.count()).select_from(Membership).where(Membership.org_id == ctx.org.id, Membership.role == "owner")) == 1:
        raise AtlasError("last_owner", "The organization must have an owner. Give the role to someone else first.", 409)


@router.patch("/organizations/{org_id}/members/{user_id}", status_code=204)
def change_role(user_id: uuid.UUID, body: RolePatch, ctx: ORG("members.manage")):
    m = _member(ctx, user_id)
    if ctx.role != "owner" and ("owner" in (m.role, body.role)):
        raise forbidden("Only an owner can give or take the owner role")
    if body.role != "owner":
        _keep_an_owner(ctx, m)
    before, m.role = m.role, body.role
    ctx.audit("member.role_changed", None, user=str(user_id), before=before, after=body.role, name=ctx.db.get(User, user_id).name)


@router.delete("/organizations/{org_id}/members/{user_id}", status_code=204)
def remove_member(user_id: uuid.UUID, ctx: ORG()):
    if user_id != ctx.user.id:  # anyone may leave
        ctx.need("members.manage")
    m = _member(ctx, user_id)
    if m.role == "owner" and ctx.role != "owner":
        raise forbidden("Only an owner can remove an owner")
    _keep_an_owner(ctx, m)
    # Roles in single cities go too: otherwise a later invitation as a viewer would bring back an old administrator.
    cities = select(Workspace.id).where(Workspace.org_id == ctx.org.id)
    ctx.db.execute(delete(WorkspaceMember).where(WorkspaceMember.user_id == user_id, WorkspaceMember.workspace_id.in_(cities)))
    ctx.db.delete(m)
    ctx.audit("member.removed", None, user=str(user_id), name=ctx.db.get(User, user_id).name)


# ——— invitations: ATLAS sends no email, the inviter passes the link on
@router.get("/organizations/{org_id}/invitations")
def invitations(ctx: ORG("members.manage")):
    rows = ctx.db.scalars(select(Invitation).where(Invitation.org_id == ctx.org.id, Invitation.accepted_at.is_(None), Invitation.expires_at > datetime.now(UTC)).order_by(Invitation.created_at.desc()))
    return {"items": [{"id": str(i.id), "email": i.email, "role": i.role, "expires_at": iso(i.expires_at)} for i in rows]}


@router.post("/organizations/{org_id}/invitations", status_code=201)
def invite(body: NewInvitation, ctx: ORG("members.manage")):
    ratelimit.hit("invite", str(ctx.org.id))
    if ctx.db.scalar(select(Membership.id).join(User, User.id == Membership.user_id).where(Membership.org_id == ctx.org.id, User.email == body.email)):
        raise AtlasError("already_member", "This person is already a member", 409)
    for old in ctx.db.scalars(select(Invitation).where(Invitation.org_id == ctx.org.id, Invitation.email == body.email, Invitation.accepted_at.is_(None))):
        ctx.db.delete(old)
    token = new_token()
    inv = Invitation(org_id=ctx.org.id, email=body.email, role=body.role, token_hash=token_hash(token), created_by=ctx.user.id, expires_at=datetime.now(UTC) + timedelta(days=INVITATION_DAYS))
    ctx.db.add(inv)
    ctx.db.flush()
    ctx.audit("member.invited", inv, role=body.role)
    # The token is shown once; only its digest is stored.
    return {"id": str(inv.id), "email": inv.email, "role": inv.role, "expires_at": iso(inv.expires_at), "token": token}


@router.delete("/organizations/{org_id}/invitations/{invitation_id}", status_code=204)
def revoke(invitation_id: uuid.UUID, ctx: ORG("members.manage")):
    inv = ctx.db.get(Invitation, invitation_id)
    if not inv or inv.org_id != ctx.org.id:
        raise not_found("Invitation")
    ctx.db.delete(inv)


# ——— administration
@router.get("/organizations/{org_id}/audit")
def audit(ctx: ORG("audit.view"), limit: Limit = 50, offset: Offset = 0):
    q = select(AuditLog, User.name, Workspace.name).outerjoin(User, User.id == AuditLog.user_id).outerjoin(Workspace, Workspace.id == AuditLog.workspace_id).where(
        AuditLog.org_id == ctx.org.id).order_by(AuditLog.id.desc())
    return page(ctx.db, q.with_only_columns(AuditLog, User.name.label("user_name"), Workspace.name.label("ws_name")), limit, offset, lambda r: {
        "id": r[0].id, "action": r[0].action, "user": r[1], "workspace": r[2], "workspace_id": str(r[0].workspace_id) if r[0].workspace_id else None,
        "subject_type": r[0].subject_type, "subject_id": r[0].subject_id, "data": r[0].data, "created_at": iso(r[0].created_at)})


WORTH_A_LOOK = ("sign_in_failed", "sign_in_blocked", "code_failed", "password_changed", "password_reset", "two_step_off", "two_step_reset")


def _safety(ctx: Ctx) -> dict:
    """Backups, errors of the server, and trouble with signing in of the members of this organization only. Addresses are shown to nobody but the person."""
    db, now = ctx.db, datetime.now(UTC)
    b = backup.state(db)
    keep = lambda r: r and {k: r[k] for k in ("at", "status", "size_bytes", "copied", "error", "checked_at", "check_ok")}  # noqa: E731
    members = select(Membership.user_id).where(Membership.org_id == ctx.org.id)
    rows = db.execute(select(SystemEvent, User.name).join(User, User.id == SystemEvent.user_id).where(SystemEvent.user_id.in_(members), SystemEvent.kind.in_(WORTH_A_LOOK)).order_by(SystemEvent.id.desc()).limit(20)).all()
    count = lambda *kinds: db.scalar(select(func.count()).select_from(SystemEvent).where(SystemEvent.kind.in_(kinds), SystemEvent.created_at > now - timedelta(days=7)))  # noqa: E731
    return {"backup": {**b, "last_good": keep(b["last_good"]), "last": keep(b["last"])}, "errors_7_days": count("server_error", "job_error"), "refused_7_days": count("refused_cross_site"),
            "events": [{"id": e.id, "kind": e.kind, "user": n, "created_at": iso(e.created_at)} for e, n in rows]}


@router.get("/organizations/{org_id}/administration")
def administration(ctx: ORG("audit.view")):
    db, org = ctx.db, ctx.org.id
    count = lambda model, *where: db.scalar(select(func.count()).select_from(model).where(*where))  # noqa: E731
    jobs = dict(db.execute(select(Job.status, func.count()).where(Job.org_id == org).group_by(Job.status)).all())
    failed = db.execute(select(Job, Workspace.name).join(Workspace, Workspace.id == Job.workspace_id).where(Job.org_id == org, Job.status == "failed").order_by(Job.created_at.desc()).limit(10)).all()
    usage = db.execute(select(AIUsage.provider, AIUsage.model, func.count(), func.sum(AIUsage.input_tokens), func.sum(AIUsage.output_tokens)).where(
        AIUsage.org_id == org, AIUsage.created_at > datetime.now(UTC) - timedelta(days=30)).group_by(AIUsage.provider, AIUsage.model)).all()
    return {
        "members": count(Membership, Membership.org_id == org), "workspaces": count(Workspace, Workspace.org_id == org), "datasets": count(Dataset, Dataset.org_id == org),
        "features": db.scalar(select(func.coalesce(func.sum(DatasetVersion.feature_count), 0)).join(Dataset, Dataset.id == DatasetVersion.dataset_id).where(Dataset.org_id == org)),
        "jobs": jobs, "oldest_queued_at": iso(db.scalar(select(func.min(Job.created_at)).where(Job.org_id == org, Job.status == "queued"))),
        "failed_jobs": [{"id": str(j.id), "kind": j.kind, "workspace": w, "workspace_id": str(j.workspace_id), "error": j.error, "created_at": iso(j.created_at)} for j, w in failed],
        "ai": {"provider": settings().ai_provider, "model": settings().ai_model if settings().ai_provider != "local" else None,
               "usage_30_days": [{"provider": p, "model": m, "requests": n, "input_tokens": i, "output_tokens": o} for p, m, n, i, o in usage]},
        "safety": _safety(ctx),
        "limits": {"max_upload_mb": settings().max_upload_mb, "max_features_per_import": settings().max_features_per_import, "retention_days": ctx.org.retention_days},
    }
