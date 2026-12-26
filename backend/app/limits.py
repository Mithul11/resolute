"""Daily limits for the web app: per visitor, per network, and for the whole app.

A visitor is a random id in an HttpOnly cookie. Clearing cookies gives a new id,
so each network address is counted too, stored only as a keyed hash (never the
address). The whole app has its own limit to protect API credits. Days are
counted in India time and reset at midnight IST.
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone

from sqlalchemy import Column, Integer, PrimaryKeyConstraint, String, Table, select
from sqlalchemy.engine import Engine

from app.db import metadata

IST = timezone(timedelta(hours=5, minutes=30))

usage = Table(
    "usage", metadata,
    Column("day", String(10), nullable=False),
    Column("key", String(80), nullable=False),  # visitor:<id>, network:<hash> or app
    Column("count", Integer, nullable=False),
    PrimaryKeyConstraint("day", "key"),
)


def network_key(address: str, secret: str) -> str:
    """A keyed hash of the network address. The address itself is never stored."""
    return hmac.new(secret.encode(), address.encode(), hashlib.sha256).hexdigest()[:32]


class Limits:
    def __init__(self, engine: Engine, *, visitor: int, network: int, app: int,
                 now: Callable[[], datetime] = lambda: datetime.now(UTC),
                 scope: str = "", what: str = "") -> None:
        """`scope` keeps separate counts for one feature ("" is the money goals, as before);
        `what` names that feature's uses in the messages, such as "research steps"."""
        self.engine, self.now = engine, now
        self.limits = {"visitor": visitor, "network": network, "app": app}
        self.prefix = f"{scope}:" if scope else ""
        self.messages = MESSAGES if not scope else {k: v.replace("{what}", what or scope)
                                                    for k, v in SCOPED.items()}
        usage.create(engine, checkfirst=True)

    def _day(self) -> str:
        return self.now().astimezone(IST).date().isoformat()

    def try_use(self, visitor_id: str, network_hash: str) -> str | None:
        """Count one use. Returns None if allowed, else the reason (nothing counted)."""
        day = self._day()
        p = self.prefix
        keys = {"visitor": f"{p}visitor:{visitor_id}", "network": f"{p}network:{network_hash}", "app": f"{p}app"}
        with self.engine.begin() as conn:
            counts = {k: conn.execute(select(usage.c.count).where(
                (usage.c.day == day) & (usage.c.key == key))).scalar() or 0 for k, key in keys.items()}
            for kind in ("app", "network", "visitor"):
                if counts[kind] >= self.limits[kind]:
                    return self.messages[kind].format(limit=self.limits[kind])
            for kind, key in keys.items():
                if counts[kind]:
                    conn.execute(usage.update().where((usage.c.day == day) & (usage.c.key == key))
                                 .values(count=counts[kind] + 1))
                else:
                    conn.execute(usage.insert().values(day=day, key=key, count=1))
        return None


MESSAGES = {
    "visitor": "You've started {limit} goals today, the daily limit. It resets at midnight India time.",
    "network": "{limit} goals have been started from your network today, the daily limit. "
               "It resets at midnight India time.",
    "app": "Resolute has reached its limit of {limit} goals for today, to protect its API credits. "
           "It resets at midnight India time.",
}

SCOPED = {
    "visitor": "You've used {limit} {what} today, the daily limit. It resets at midnight India time.",
    "network": "{limit} {what} have been used from your network today, the daily limit. "
               "It resets at midnight India time.",
    "app": "Resolute has reached its limit of {limit} {what} for today, to protect its API credits. "
           "It resets at midnight India time.",
}
