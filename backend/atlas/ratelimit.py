"""Fixed-window limits kept in PostgreSQL, so they hold across several API processes."""
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from .config import settings
from .db import counters
from .errors import AtlasError

LIMITS = {  # action: (hits, seconds); the limit of registrations comes from the settings
    "login": (10, 300), "login_ip": (60, 300), "register": (0, 3600), "import": (60, 3600), "analysis": (300, 3600),
    "ai": (120, 3600), "report": (60, 3600), "invite": (50, 3600), "password": (10, 3600), "code": (10, 3600),
}


def hit(action: str, who: str) -> None:
    limit, seconds = LIMITS[action]
    if action == "register":
        limit = settings().registrations_per_hour
    now = datetime.now(UTC)
    start = datetime.fromtimestamp(now.timestamp() // seconds * seconds, UTC)
    # Its own transaction: a failed login rolls back the request but must still be counted.
    with counters().begin() as s:
        hits = s.execute(text(
            'insert into rate_buckets(key, "window", hits) values (:k, :w, 1) '
            'on conflict (key, "window") do update set hits = rate_buckets.hits + 1 returning hits'),
            {"k": f"{action}:{who}"[:200], "w": start}).scalar_one()
    if hits > limit:
        retry = int((start + timedelta(seconds=seconds) - now).total_seconds()) + 1
        raise AtlasError("rate_limited", "Too many attempts, try again later", 429, {"retry_after": retry})
