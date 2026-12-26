"""python -m atlas.admin reset-password <email>
python -m atlas.admin reset-two-step <email>
python -m atlas.admin rotate-secrets

ATLAS sends no email, so a forgotten password is replaced by the administrator of the server, who has access to this command line.
Prints a one-time random password. All devices of that person are signed out; the person changes the password in Settings.
reset-two-step turns two-step sign-in off for someone who has lost the phone and the recovery codes. Make sure that it is really that person who asks.
rotate-secrets closes all stored secrets with the first key of ATLAS_SECRET_KEYS again.
"""
import secrets
import sys

from sqlalchemy import delete, func, select

from . import twofactor, vault
from .db import session_scope
from .models import AuditLog, Membership, SystemEvent, User, UserSession
from .security import hash_password


def _account(db, email: str) -> User | None:
    return db.scalar(select(User).where(func.lower(User.email) == email.strip().lower()))


def _record(db, user: User, action: str) -> None:
    db.execute(delete(UserSession).where(UserSession.user_id == user.id))
    db.add(SystemEvent(kind=action.removeprefix("user."), user_id=user.id))
    for org_id in db.scalars(select(Membership.org_id).where(Membership.user_id == user.id)):
        db.add(AuditLog(org_id=org_id, user_id=user.id, action=action, subject_type="user", subject_id=str(user.id), data={}))


def reset_two_step(email: str) -> bool:
    with session_scope() as db:
        user = _account(db, email)
        if user:
            twofactor.turn_off(user)
            _record(db, user, "user.two_step_reset")
        return user is not None


def reset_password(email: str) -> str | None:
    """Returns the new password, or nothing when there is no such account."""
    with session_scope() as db:
        user = _account(db, email)
        if not user:
            return None
        password = secrets.token_urlsafe(12)
        user.password_hash = hash_password(password)
        _record(db, user, "user.password_reset")
        return password


def rotate_secrets() -> int:
    """Returns how many accounts were written again."""
    with session_scope() as db:
        users = db.scalars(select(User).where(User.totp_secret.is_not(None) | User.totp_offered.is_not(None)).with_for_update()).all()
        for user in users:
            if user.totp_secret:
                user.totp_secret = twofactor.seal(user, twofactor.secret_of(user))
            if user.totp_offered:
                user.totp_offered = twofactor.seal(user, twofactor.secret_of(user, offered=True))
        return len(users)


def main() -> None:
    if sys.argv[1:] == ["rotate-secrets"]:
        print(f"Accounts with two-step sign-in written again: {rotate_secrets()}. Key in use: {vault.current_key_id()}")
        return
    if len(sys.argv) != 3 or sys.argv[1] not in ("reset-password", "reset-two-step"):
        sys.exit(__doc__)
    if sys.argv[1] == "reset-two-step":
        if not reset_two_step(sys.argv[2]):
            sys.exit("There is no account with this email address.")
        print("Two-step sign-in is off, all devices of this person are signed out.")
        return
    password = reset_password(sys.argv[2])
    if not password:
        sys.exit("There is no account with this email address.")
    print(f"New password: {password}\nHand it over in person or through a channel you trust. It can be changed in Settings.")


if __name__ == "__main__":
    main()
