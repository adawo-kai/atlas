"""File storage. Only this module knows where files live, so an S3-compatible backend can replace it (see ATLAS_DECISIONS.md)."""
import hashlib
import uuid
from pathlib import Path
from typing import BinaryIO

from .config import settings
from .errors import AtlasError


def _path(key: str) -> Path:
    # Keys are always generated here as <org>/<uuid>; user file names never reach the file system.
    org, name = key.split("/")
    return settings().storage_dir / str(uuid.UUID(org)) / str(uuid.UUID(name))


def save(org_id: uuid.UUID, stream: BinaryIO, max_bytes: int) -> tuple[str, int, str]:
    key = f"{org_id}/{uuid.uuid4()}"
    path = _path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    size, digest = 0, hashlib.sha256()
    try:
        with path.open("xb") as out:
            while chunk := stream.read(1 << 20):
                size += len(chunk)
                if size > max_bytes:
                    raise AtlasError("file_too_big", f"The file is larger than {max_bytes // (1 << 20)} MB", 413)
                digest.update(chunk)
                out.write(chunk)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return key, size, digest.hexdigest()


def open_path(key: str) -> Path:
    return _path(key)


def delete(key: str) -> None:
    _path(key).unlink(missing_ok=True)
