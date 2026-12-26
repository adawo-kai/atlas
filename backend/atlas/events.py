"""The record of the server: sign-ins, refused requests, unexpected errors.

Written in a transaction of its own, because the request it is about is often rolled back. A flood of refused requests must not fill the disk, so at most
PER_MINUTE records are written in one minute by one process. Requests of other sites need no account, so they have a small budget of their own
and cannot push the sign-ins out of the record. Passwords, codes, tokens and request bodies never come here.
"""
import json
import logging
import threading
import time
import uuid

from sqlalchemy import text

from .db import counters

log = logging.getLogger("atlas.events")
PER_MINUTE, STRANGERS_PER_MINUTE, KEEP_DAYS = 240, 30, 180
SIGN_IN = ("sign_in", "sign_in_failed", "code_failed", "sign_in_blocked", "sign_out", "password_changed", "password_reset", "two_step_on", "two_step_off", "two_step_reset", "registered", "session_ended")
_lock, _minute = threading.Lock(), {True: [0, 0], False: [0, 0]}


def _room(stranger: bool) -> bool:
    now, count = int(time.monotonic() // 60), _minute[stranger]
    with _lock:
        if count[0] != now:
            count[:] = [now, 0]
        count[1] += 1
        return count[1] <= (STRANGERS_PER_MINUTE if stranger else PER_MINUTE)


def record(kind: str, user_id: uuid.UUID | None = None, ip: str | None = None, request_id: str | None = None, **data) -> None:
    if not _room(kind == "refused_cross_site"):
        return
    try:
        with counters().begin() as c:
            c.execute(text("insert into system_events(kind, user_id, ip, request_id, data) values (:k, :u, :i, :r, cast(:d as jsonb))"),
                      {"k": kind[:40], "u": user_id, "i": (ip or "")[:64] or None, "r": request_id, "d": json.dumps(data, ensure_ascii=False, default=str)[:4000]})
    except Exception as e:  # the record must never break the request
        log.warning("event %s was not recorded: %s", kind, type(e).__name__)
