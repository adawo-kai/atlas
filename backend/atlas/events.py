"""The record of the server: sign-ins, refused requests, unexpected errors.

Written in a transaction of its own, because the request it is about is often rolled back. A flood of refused requests must not fill the disk, so at most
PER_MINUTE records are written in one minute by one process. Passwords, codes, tokens and request bodies never come here.
"""
import json
import logging
import threading
import time
import uuid

from sqlalchemy import text

from .db import counters

log = logging.getLogger("atlas.events")
PER_MINUTE, KEEP_DAYS = 240, 180
SIGN_IN = ("sign_in", "sign_in_failed", "code_failed", "sign_in_blocked", "sign_out", "password_changed", "password_reset", "two_step_on", "two_step_off", "two_step_reset", "registered", "session_ended")
_lock, _minute = threading.Lock(), [0, 0]


def _room() -> bool:
    now = int(time.monotonic() // 60)
    with _lock:
        if _minute[0] != now:
            _minute[:] = [now, 0]
        _minute[1] += 1
        return _minute[1] <= PER_MINUTE


def record(kind: str, user_id: uuid.UUID | None = None, ip: str | None = None, request_id: str | None = None, **data) -> None:
    if not _room():
        return
    try:
        with counters().begin() as c:
            c.execute(text("insert into system_events(kind, user_id, ip, request_id, data) values (:k, :u, :i, :r, cast(:d as jsonb))"),
                      {"k": kind[:40], "u": user_id, "i": (ip or "")[:64] or None, "r": request_id, "d": json.dumps(data, ensure_ascii=False, default=str)[:4000]})
    except Exception as e:  # the record must never break the request
        log.warning("event %s was not recorded: %s", kind, type(e).__name__)
