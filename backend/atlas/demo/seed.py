"""python -m atlas.demo.seed [--reset] [--ru]

Creates a demonstration user, organization and city. The password is random and is written to .local/demo-login.txt, which git ignores.
"""
import secrets
import sys

from sqlalchemy import select, text

from ..config import ROOT, settings
from ..db import session_scope
from ..models import Membership, Organization, User
from ..security import hash_password
from .build import create_demo

EMAIL, ORG = "demo@atlas.example", "ATLAS Demo"
LOGIN = ROOT / ".local" / "demo-login.txt"


def main() -> None:
    if settings().is_production:
        sys.exit("The demonstration account is not created in production. Create a demo city inside your organization instead.")
    reset = "--reset" in sys.argv
    with session_scope(180) as db:
        user = db.scalar(select(User).where(User.email == EMAIL))
        org = db.scalar(select(Organization).join(Membership).where(Membership.user_id == user.id, Organization.name == ORG)) if user else None
        if org and not reset:
            print(f"The demonstration already exists. Sign-in details: {LOGIN}")
            return
        if org:
            db.delete(org)
            db.flush()
        if user and "--ru" in sys.argv:
            user.locale = "ru"
        if not user or not LOGIN.exists():
            password = secrets.token_urlsafe(12)
            if user:
                user.password_hash = hash_password(password)
            else:
                user = User(email=EMAIL, name="Demo", password_hash=hash_password(password), locale="ru" if "--ru" in sys.argv else "en")
                db.add(user)
            LOGIN.parent.mkdir(exist_ok=True)
            LOGIN.write_text(f"http://127.0.0.1:3010\nemail: {EMAIL}\npassword: {password}\n", "utf-8")
            db.flush()
        org = Organization(name=ORG, default_locale=user.locale)
        db.add(org)
        db.flush()
        db.add(Membership(org_id=org.id, user_id=user.id, role="owner"))
        create_demo(db, org, user, lambda step, pct: print(f"\r{pct:3d}%", end="", flush=True))
        db.execute(text("analyze"))
    print(f"\rDemonstration city created. Sign-in details: {LOGIN}")


if __name__ == "__main__":
    main()
