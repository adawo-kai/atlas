"""python -m atlas.admin reset-password <email>

ATLAS sends no email, so a forgotten password is replaced by the administrator of the server, who has access to this command line.
Prints a one-time random password. All devices of that person are signed out; the person changes the password in Settings.
"""
import secrets
import sys

from sqlalchemy import delete, func, select

from .db import session_scope
from .models import AuditLog, Membership, User, UserSession
from .security import hash_password


def reset_password(email: str) -> str | None:
    """Returns the new password, or nothing when there is no such account."""
    with session_scope() as db:
        user = db.scalar(select(User).where(func.lower(User.email) == email.strip().lower()))
        if not user:
            return None
        password = secrets.token_urlsafe(12)
        user.password_hash = hash_password(password)
        db.execute(delete(UserSession).where(UserSession.user_id == user.id))
        for org_id in db.scalars(select(Membership.org_id).where(Membership.user_id == user.id)):
            db.add(AuditLog(org_id=org_id, user_id=user.id, action="user.password_reset", subject_type="user", subject_id=str(user.id), data={}))
        return password


def main() -> None:
    if len(sys.argv) != 3 or sys.argv[1] != "reset-password":
        sys.exit(__doc__)
    password = reset_password(sys.argv[2])
    if not password:
        sys.exit("There is no account with this email address.")
    print(f"New password: {password}\nHand it over in person or through a channel you trust. It can be changed in Settings.")


if __name__ == "__main__":
    main()
