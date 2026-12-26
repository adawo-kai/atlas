"""Encryption of secrets that the server must be able to read back: AES-256-GCM with keys that are never in the database.

A stored value looks like v1.<key id>.<nonce and ciphertext>. It is bound to its owner, so a value moved to another row does not open.
ATLAS_SECRET_KEYS holds one or more keys: the first one closes, all of them open. To change the key put the new one in front, run
"python -m atlas.admin rotate-secrets", then remove the old one. Keep the old key as long as the archives made
before: without it their data is restored, but the people in them must set two-step sign-in up again.
"""
import base64
import hashlib
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .config import settings
from .errors import AtlasError

FORMAT = "v1"


class VaultError(AtlasError):
    def __init__(self, message: str):
        super().__init__("vault", message, 503)


def new_key() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()


def key_id(key: bytes) -> str:
    return hashlib.sha256(b"atlas key id" + key).hexdigest()[:8]


def parse_key(text: str) -> bytes:
    try:
        key = base64.urlsafe_b64decode(text.strip())
    except ValueError:
        key = b""
    if len(key) != 32:
        raise VaultError("A key must be 32 bytes in base64")  # the value itself is never repeated
    return key


def _keys() -> list[bytes]:
    return [parse_key(k) for k in settings().secret_keys.get_secret_value().split(",") if k.strip()]


def seal(text: str, owner: str) -> str:
    keys = _keys()
    if not keys:
        raise VaultError("The server has no ATLAS_SECRET_KEYS, so secrets cannot be stored")
    nonce = secrets.token_bytes(12)
    data = nonce + AESGCM(keys[0]).encrypt(nonce, text.encode(), owner.encode())
    return f"{FORMAT}.{key_id(keys[0])}.{base64.urlsafe_b64encode(data).decode()}"


def is_sealed(value: str) -> bool:
    return value.startswith(FORMAT + ".")


def reveal(value: str, owner: str) -> str:
    if not is_sealed(value):
        return value  # written before encryption was introduced; migration 0003 closes such values
    _, wanted, data = value.split(".", 2)
    key = next((k for k in _keys() if key_id(k) == wanted), None)
    if key is None:
        raise VaultError(f"The key {wanted} is not among ATLAS_SECRET_KEYS")
    raw = base64.urlsafe_b64decode(data)
    try:
        return AESGCM(key).decrypt(raw[:12], raw[12:], owner.encode()).decode()
    except InvalidTag:
        raise VaultError("A stored secret was changed or belongs to another account") from None


def current_key_id() -> str | None:
    keys = _keys()
    return key_id(keys[0]) if keys else None
