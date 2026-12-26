"""Two-step sign-in: six-digit codes of an authenticator app (RFC 6238: SHA-1, 30 seconds) and one-time recovery codes.

The secret has to be readable for the server, so it is encrypted with a key that is outside the database (vault.py): a copy of the database alone
gives no codes. Recovery codes are random 80-bit values, only their digests are stored.
"""
import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

import segno
from sqlalchemy.orm import Session

from . import vault
from .errors import AtlasError
from .models import User
from .security import token_hash

STEP_S, RECOVERY_CODES = 30, 10


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def _owner(user: User) -> str:
    return f"totp:{user.id}"


def seal(user: User, secret: str) -> str:
    return vault.seal(secret, _owner(user))


def secret_of(user: User, offered: bool = False) -> str:
    return vault.reveal(user.totp_offered if offered else user.totp_secret, _owner(user))


def code_at(secret: str, step: int) -> str:
    digest = hmac.new(base64.b32decode(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    start = digest[-1] & 15
    return f"{(struct.unpack('>I', digest[start:start + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def matching_step(secret: str, code: str, after: int | None = None) -> int | None:
    """The step the code belongs to. The clock of the phone may be off by one step; a step that was used is not accepted again."""
    if not code.isascii():  # compare_digest does not take other letters
        return None
    now = int(time.time()) // STEP_S
    found = None
    for step in (now - 1, now, now + 1):
        if hmac.compare_digest(code_at(secret, step), code) and (after is None or step > after):
            found = step
    return found


def offer(secret: str, email: str) -> dict:
    uri = f"otpauth://totp/{quote(f'ATLAS:{email}')}?secret={secret}&issuer=ATLAS"
    return {"secret": secret, "uri": uri, "qr": segno.make_qr(uri, error="m").svg_data_uri(scale=5, border=4, light="#ffffff")}


def new_recovery_codes(user: User) -> list[str]:
    raw = [base64.b32encode(secrets.token_bytes(10)).decode().lower() for _ in range(RECOVERY_CODES)]
    user.recovery_hashes = [token_hash(c) for c in raw]
    return ["-".join(c[i:i + 4] for i in range(0, 16, 4)) for c in raw]


def turn_off(user: User) -> None:
    user.totp_secret = user.totp_offered = user.totp_last_step = user.recovery_hashes = None


def spend(db: Session, user: User, code: str) -> None:
    """Accept a code of the app or a recovery code, each once. The row is locked, so two requests cannot use the same code."""
    db.refresh(user, with_for_update=True)
    code = "".join(c for c in code if c.isalnum()).lower()
    if user.totp_secret and len(code) == 6 and code.isascii() and code.isdigit():
        if step := matching_step(secret_of(user), code, user.totp_last_step):
            user.totp_last_step = step
            return
    elif (digest := token_hash(code)) in (user.recovery_hashes or []):
        user.recovery_hashes = [h for h in user.recovery_hashes if h != digest]
        return
    raise AtlasError("bad_code", "The code is wrong or was already used", 401)
