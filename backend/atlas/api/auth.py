import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from zoneinfo import available_timezones

from fastapi import APIRouter, Request, Response
from pydantic import AfterValidator, StringConstraints
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from .. import events, ratelimit, twofactor
from ..access import COOKIE, DB, CurrentUser, client_ip, permissions_of
from ..config import settings
from ..errors import AtlasError, not_found
from ..models import AuditLog, Invitation, Membership, Notification, Organization, SystemEvent, User, UserSession, Workspace, WorkspaceMember
from ..security import hash_password, new_token, token_hash, verify_password
from .common import Body, Email, Name, iso

router = APIRouter(tags=["account"])
COMMON = {"password", "qwerty", "123456", "letmein", "welcome", "administrator", "iloveyou", "йцукен", "пароль"}


def _strong(v: str) -> str:
    low = v.lower()
    if len(set(v)) < 5 or any(low.startswith(c) and len(low) < len(c) + 6 for c in COMMON):
        raise ValueError("this password is too easy to guess")
    return v


Password = Annotated[str, StringConstraints(min_length=10, max_length=200), AfterValidator(_strong)]


Code = Annotated[str, StringConstraints(min_length=1, max_length=40)]


class Register(Body):
    email: Email
    name: Name
    password: Password
    locale: Literal["en", "ru"] = "en"
    invitation: str | None = None


class Login(Body):
    email: Email
    password: Annotated[str, StringConstraints(max_length=200)]
    code: Code | None = None  # asked for when two-step sign-in is on


class Profile(Body):
    name: Name | None = None
    locale: Literal["en", "ru"] | None = None
    units: Literal["metric", "imperial"] | None = None
    timezone: str | None = None


class PasswordChange(Body):
    current: Annotated[str, StringConstraints(max_length=200)]
    new: Password


class TwoStepStart(Body):
    password: Annotated[str, StringConstraints(max_length=200)]


class TwoStepConfirm(Body):
    code: Code


class TwoStepOff(TwoStepStart):
    code: Code


def _agent(request: Request) -> str:
    return (request.headers.get("user-agent") or "")[:300]


def _start_session(db: DB, request: Request, response: Response, user: User) -> None:
    token = new_token()
    days = settings().session_days
    db.add(UserSession(user_id=user.id, token_hash=token_hash(token), user_agent=_agent(request), expires_at=datetime.now(UTC) + timedelta(days=days)))
    response.set_cookie(COOKIE, token, max_age=days * 86400, httponly=True, samesite="lax", secure=settings().cookie_secure, path="/")


def _me(db: DB, user: User) -> dict:
    rows = db.execute(select(Organization, Membership.role).join(Membership).where(Membership.user_id == user.id).order_by(Organization.name)).all()
    return {
        "user": {"id": str(user.id), "email": user.email, "name": user.name, "locale": user.locale, "units": user.units, "timezone": user.timezone,
                 "two_step": user.totp_secret is not None, "recovery_left": len(user.recovery_hashes or [])},
        "organizations": [{"id": str(o.id), "name": o.name, "role": r, "permissions": permissions_of(r), "default_locale": o.default_locale} for o, r in rows],
        "unread": db.scalar(select(func.count()).select_from(Notification).where(Notification.user_id == user.id, Notification.read_at.is_(None))),
    }


def _invitation(db: DB, token: str, lock: bool = False) -> Invitation:
    q = select(Invitation).where(Invitation.token_hash == token_hash(token[:200]), Invitation.accepted_at.is_(None), Invitation.expires_at > datetime.now(UTC))
    found = db.scalar(q.with_for_update() if lock else q)
    if not found:
        raise not_found("Invitation")
    return found


def _accept(db: DB, user: User, token: str) -> Organization:
    inv = _invitation(db, token, lock=True)
    if inv.email != user.email:
        raise AtlasError("invitation_other_email", "This invitation was made for another email address", 403)
    if not db.scalar(select(Membership.id).where(Membership.org_id == inv.org_id, Membership.user_id == user.id)):
        db.execute(delete(WorkspaceMember).where(WorkspaceMember.user_id == user.id, WorkspaceMember.workspace_id.in_(select(Workspace.id).where(Workspace.org_id == inv.org_id))))
        db.add(Membership(org_id=inv.org_id, user_id=user.id, role=inv.role))
    inv.accepted_at = datetime.now(UTC)
    db.add(AuditLog(org_id=inv.org_id, user_id=user.id, action="member.joined", subject_type="user", subject_id=str(user.id), data={"name": user.name, "role": inv.role}))
    return db.get(Organization, inv.org_id)


@router.post("/auth/register", status_code=201)
def register(body: Register, request: Request, response: Response, db: DB):
    ratelimit.hit("register", client_ip(request))
    if body.invitation:
        _invitation(db, body.invitation)
    elif not settings().allow_registration:
        raise AtlasError("registration_closed", "Registration is open by invitation only", 403)
    if body.password.lower() in (body.email, body.email.split("@")[0]):
        raise AtlasError("password_is_email", "The password must differ from the email address", 422)
    user = User(email=body.email, name=body.name, password_hash=hash_password(body.password), locale=body.locale)
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        raise AtlasError("email_taken", "An account with this email already exists", 409) from None
    if body.invitation:
        _accept(db, user, body.invitation)
    _start_session(db, request, response, user)
    db.flush()
    return _me(db, user)


@router.post("/auth/login")
def login(body: Login, request: Request, response: Response, db: DB):
    ip = client_ip(request)
    user = db.scalar(select(User).where(User.email == body.email))
    known = user.id if user else None  # an address that nobody has is not written down
    try:
        ratelimit.hit("login_ip", ip)
        ratelimit.hit("login", body.email)
    except AtlasError:
        events.record("sign_in_blocked", known, ip)
        raise
    if not verify_password(body.password, user.password_hash if user else None):
        events.record("sign_in_failed", known, ip)
        raise AtlasError("bad_credentials", "The email or the password is wrong", 401)
    if user.totp_secret:
        if not body.code:
            raise AtlasError("code_required", "Enter the code of the authenticator app", 401)
        try:
            ratelimit.hit("code", str(user.id))
            twofactor.spend(db, user, body.code)
        except AtlasError as e:
            db.rollback()  # lets go of the row of the account, which the record refers to
            events.record("code_failed", known, ip, code=e.code)
            raise
    _start_session(db, request, response, user)
    db.add(SystemEvent(kind="sign_in", user_id=user.id, ip=ip, data={"agent": _agent(request)}))
    return _me(db, user)


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response, db: DB):
    if token := request.cookies.get(COOKIE):
        db.execute(delete(UserSession).where(UserSession.token_hash == token_hash(token)))
    response.delete_cookie(COOKIE, path="/", httponly=True, samesite="lax", secure=settings().cookie_secure)


@router.get("/auth/me")
def me(db: DB, user: CurrentUser):
    return _me(db, user)


@router.patch("/auth/me")
def update_me(body: Profile, db: DB, user: CurrentUser):
    if body.timezone and body.timezone not in available_timezones():
        raise AtlasError("timezone_unknown", "Unknown time zone", 422)
    for k, v in body.model_dump(exclude_unset=True, exclude_none=True).items():
        setattr(user, k, v)
    db.flush()
    return _me(db, user)


@router.post("/auth/password", status_code=204)
def change_password(body: PasswordChange, request: Request, db: DB, user: CurrentUser):
    _know_password(user, body.current)
    user.password_hash = hash_password(body.new)
    db.add(SystemEvent(kind="password_changed", user_id=user.id, ip=client_ip(request)))
    db.execute(delete(UserSession).where(UserSession.user_id == user.id, UserSession.token_hash != token_hash(request.cookies[COOKIE])))


def _record(db: DB, user: User, action: str) -> None:
    db.add(SystemEvent(kind=action.removeprefix("user."), user_id=user.id))
    for org_id in db.scalars(select(Membership.org_id).where(Membership.user_id == user.id)):
        db.add(AuditLog(org_id=org_id, user_id=user.id, action=action, subject_type="user", subject_id=str(user.id), data={}))


def _know_password(user: User, password: str) -> None:
    ratelimit.hit("password", str(user.id))
    if not verify_password(password, user.password_hash):
        raise AtlasError("bad_credentials", "The current password is wrong", 403)


@router.post("/auth/two-step")
def two_step_start(body: TwoStepStart, db: DB, user: CurrentUser):
    """A new secret for the authenticator app. Nothing changes until a code made with it is shown."""
    _know_password(user, body.password)
    if user.totp_secret:
        raise AtlasError("two_step_on", "Two-step sign-in is already on", 409)
    secret = twofactor.new_secret()
    user.totp_offered = twofactor.seal(user, secret)
    return twofactor.offer(secret, user.email)


@router.post("/auth/two-step/confirm")
def two_step_confirm(body: TwoStepConfirm, request: Request, db: DB, user: CurrentUser):
    """Turns two-step sign-in on. The recovery codes are shown this once; all other devices are signed out."""
    ratelimit.hit("code", str(user.id))
    db.refresh(user, with_for_update=True)
    if user.totp_secret or not user.totp_offered:
        raise AtlasError("two_step_not_started", "Start again", 409)
    step = twofactor.matching_step(twofactor.secret_of(user, offered=True), "".join(body.code.split()))
    if step is None:
        raise AtlasError("bad_code", "The code is wrong or was already used", 403)
    user.totp_secret, user.totp_offered, user.totp_last_step = user.totp_offered, None, step
    codes = twofactor.new_recovery_codes(user)
    db.execute(delete(UserSession).where(UserSession.user_id == user.id, UserSession.token_hash != token_hash(request.cookies[COOKIE])))
    _record(db, user, "user.two_step_on")
    return {"recovery_codes": codes}


@router.post("/auth/two-step/off", status_code=204)
def two_step_off(body: TwoStepOff, db: DB, user: CurrentUser):
    _know_password(user, body.password)
    ratelimit.hit("code", str(user.id))
    try:
        twofactor.spend(db, user, body.code)
    except AtlasError as e:
        raise AtlasError(e.code, e.message, 403) from None  # 401 would mean that the session has ended
    twofactor.turn_off(user)
    _record(db, user, "user.two_step_off")


@router.get("/auth/sessions")
def sessions(request: Request, db: DB, user: CurrentUser):
    current = token_hash(request.cookies[COOKIE])
    rows = db.scalars(select(UserSession).where(UserSession.user_id == user.id, UserSession.expires_at > datetime.now(UTC)).order_by(UserSession.created_at.desc()))
    return {"items": [{"id": str(s.id), "user_agent": s.user_agent, "created_at": iso(s.created_at), "current": s.token_hash == current} for s in rows]}


@router.get("/auth/activity")
def my_activity(db: DB, user: CurrentUser):
    """Sign-ins to this account, good and bad, so that a person can notice a stranger."""
    rows = db.scalars(select(SystemEvent).where(SystemEvent.user_id == user.id, SystemEvent.kind.in_(events.SIGN_IN)).order_by(SystemEvent.id.desc()).limit(30))
    return {"items": [{"id": e.id, "kind": e.kind, "ip": e.ip, "agent": e.data.get("agent"), "created_at": iso(e.created_at)} for e in rows]}


@router.delete("/auth/sessions/{session_id}", status_code=204)
def end_session(session_id: uuid.UUID, db: DB, user: CurrentUser):
    if not db.execute(delete(UserSession).where(UserSession.id == session_id, UserSession.user_id == user.id)).rowcount:
        raise not_found("Session")


@router.get("/invitations/{token}")
def show_invitation(token: str, request: Request, db: DB):
    ratelimit.hit("login_ip", client_ip(request))
    inv = _invitation(db, token)
    return {"organization": db.get(Organization, inv.org_id).name, "email": inv.email, "role": inv.role, "has_account": bool(db.scalar(select(User.id).where(User.email == inv.email)))}


@router.post("/invitations/{token}/accept")
def accept_invitation(token: str, db: DB, user: CurrentUser):
    _accept(db, user, token)
    db.flush()
    return _me(db, user)


@router.get("/notifications")
def notifications(db: DB, user: CurrentUser):
    # Only from organizations the person still belongs to.
    rows = db.scalars(select(Notification).join(Membership, (Membership.org_id == Notification.org_id) & (Membership.user_id == user.id))
                      .where(Notification.user_id == user.id).order_by(Notification.created_at.desc()).limit(50))
    return {"items": [{"id": str(n.id), "code": n.code, "data": n.data, "workspace_id": str(n.workspace_id) if n.workspace_id else None, "read": n.read_at is not None, "created_at": iso(n.created_at)} for n in rows]}


@router.post("/notifications/read", status_code=204)
def read_notifications(db: DB, user: CurrentUser):
    for n in db.scalars(select(Notification).where(Notification.user_id == user.id, Notification.read_at.is_(None))):
        n.read_at = datetime.now(UTC)
