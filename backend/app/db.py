"""Tables from SRS section 9 and the small store the graph writes to.

- Writes are idempotent (insert or ignore), so a node that runs again after a
  crash adds nothing twice. attempts are unique by (task_id, number); events by
  (goal_id, step, seq).
- The statement is never stored here. Redacted transactions live only in the
  checkpoint state; the raw file is read once and dropped.
- The database URL is never printed. Errors are reworded without it.
- Neon sleeps when idle: pool_pre_ping and pool_recycle reconnect cleanly.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, uuid4, uuid5

from sqlalchemy import (  # noqa: I001
    JSON, Boolean, Column, DateTime, ForeignKey, Integer, LargeBinary, MetaData, String, Table,
    Text, UniqueConstraint, create_engine, select, update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import QueuePool

UNFINISHED = ("running", "awaiting_approval")
SCHEMES = ("postgresql+psycopg://", "postgresql://", "postgres://")

metadata = MetaData()


def _now() -> datetime:
    return datetime.now(UTC)


def _id() -> str:
    return str(uuid4())


sessions = Table(
    "sessions", metadata,
    Column("id", String(36), primary_key=True),
    Column("created_at", DateTime(timezone=True), nullable=False, default=_now),
    Column("runs_today", Integer, nullable=False, default=0),
)
goals = Table(
    "goals", metadata,
    Column("id", String(36), primary_key=True),
    Column("session_id", ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("text", Text, nullable=False),
    Column("structured", JSON),
    Column("language", String(16)),
    Column("status", String(32), nullable=False, default="running"),
    Column("created_at", DateTime(timezone=True), nullable=False, default=_now),
)
tasks = Table(
    "tasks", metadata,
    Column("id", String(80), primary_key=True),  # goal_id:key, so a rerun writes the same row
    Column("goal_id", ForeignKey("goals.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("key", String(32), nullable=False),
    Column("position", Integer, nullable=False),
    Column("title", Text, nullable=False),
    Column("tool", String(64), nullable=False),
    Column("args", JSON, nullable=False),
    Column("depends_on", JSON, nullable=False),
    Column("done_when", Text, nullable=False),
    Column("status", String(32), nullable=False, default="pending"),
    UniqueConstraint("goal_id", "key"),
)
attempts = Table(
    "attempts", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("task_id", ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False),
    Column("number", Integer, nullable=False),
    Column("status", String(32), nullable=False),
    Column("reason", Text),  # why this attempt is a rerun
    Column("output", JSON),
    Column("error", Text),
    Column("started_at", DateTime(timezone=True), nullable=False, default=_now),
    Column("ended_at", DateTime(timezone=True)),
    UniqueConstraint("task_id", "number"),
)
evidence = Table(
    "evidence", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("attempt_id", ForeignKey("attempts.id", ondelete="CASCADE"), nullable=False),
    Column("check_name", String(64), nullable=False),
    Column("passed", Boolean, nullable=False),
    Column("detail", Text, nullable=False),
    UniqueConstraint("attempt_id", "check_name"),
)
approvals = Table(
    "approvals", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("goal_id", ForeignKey("goals.id", ondelete="CASCADE"), nullable=False),
    Column("task_id", ForeignKey("tasks.id", ondelete="CASCADE")),
    Column("kind", String(32), nullable=False),
    Column("payload", JSON, nullable=False),
    Column("decision", String(32)),
    Column("decided_at", DateTime(timezone=True)),
    UniqueConstraint("goal_id", "kind"),
)
artifacts = Table(
    "artifacts", metadata,
    Column("id", String(36), primary_key=True),
    Column("task_id", ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False),
    Column("filename", String(255), nullable=False),
    Column("mime", String(100), nullable=False),
    Column("content", LargeBinary, nullable=False),
)
events = Table(
    "events", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("goal_id", ForeignKey("goals.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("step", Integer, nullable=False),
    Column("seq", Integer, nullable=False),
    Column("type", String(32), nullable=False),
    Column("data", JSON, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, default=_now),
    UniqueConstraint("goal_id", "step", "seq"),
)
TABLES = {t.name: t for t in (sessions, goals, tasks, attempts, evidence, approvals, artifacts, events)}


class DatabaseError(RuntimeError):
    """The database can't be used. The message never holds the URL or password."""


def database_urls(raw: str) -> tuple[str, str]:
    """(SQLAlchemy URL, psycopg conninfo for LangGraph) from one DATABASE_URL."""
    text = (raw or "").strip()
    for scheme in SCHEMES:
        if text.startswith(scheme) and len(text) > len(scheme):
            rest = text[len(scheme):]
            host = urlsplit(f"postgresql://{rest}").hostname or ""
            if "." not in host and host != "localhost":
                raise ValueError("DATABASE_URL has no real host name, so it still looks like the "
                                 "example value. Paste the connection string from Neon "
                                 "(Connect, then copy the postgresql:// URL) into .env.")
            return f"postgresql+psycopg://{rest}", f"postgresql://{rest}"
    raise ValueError("DATABASE_URL must be a Postgres URL starting with postgresql://. "
                     "Its value is not shown.")


def _hide(exc: BaseException) -> DatabaseError:
    """A safe error: only the error type, never the message, which may hold the host or user."""
    reason = type(getattr(exc, "orig", None) or exc).__name__
    return DatabaseError(f"Can't use the database ({reason}). Check DATABASE_URL and that the "
                         "database is awake. The URL is not shown.")


class Store:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    @classmethod
    def connect(cls, url: str, *, application_name: str = "resolute") -> Store:
        """Open and create the tables. `url` is a SQLAlchemy URL (Postgres or SQLite)."""
        try:
            if url.startswith("sqlite"):
                memory = url in ("sqlite://", "sqlite:///:memory:")
                # One connection holds the whole in-memory database. Threads take turns with it:
                # sharing it at the same time let one run's rollback undo another run's save.
                extra = {"poolclass": QueuePool, "pool_size": 1, "max_overflow": 0} if memory else {}
                engine = create_engine(url, connect_args={"check_same_thread": False}, **extra)
            else:
                engine = create_engine(url, pool_pre_ping=True, pool_recycle=300, pool_size=5,
                                       max_overflow=5,
                                       connect_args={"connect_timeout": 15,
                                                     "application_name": application_name},
                                       hide_parameters=True)
            metadata.create_all(engine)
        except SQLAlchemyError as exc:
            raise _hide(exc) from None
        return cls(engine)

    @classmethod
    def in_memory(cls) -> Store:
        return cls.connect("sqlite://")

    def close(self) -> None:
        self.engine.dispose()

    # ---------- helpers ----------

    def _insert_ignore(self, table: Table, values: dict, keys: list[str]) -> None:
        insert = pg_insert if self.engine.dialect.name == "postgresql" else sqlite_insert
        with self.engine.begin() as conn:
            conn.execute(insert(table).values(**values).on_conflict_do_nothing(index_elements=keys))

    def _update(self, table: Table, where: Any, **values: Any) -> None:
        with self.engine.begin() as conn:
            conn.execute(update(table).where(where).values(**values))

    def rows(self, name: str) -> list[dict]:
        with self.engine.connect() as conn:
            return [dict(r._mapping) for r in conn.execute(select(TABLES[name]))]

    # ---------- sessions and goals ----------

    def create_session(self) -> str:
        sid = _id()
        with self.engine.begin() as conn:
            conn.execute(sessions.insert().values(id=sid))
        return sid

    def ensure_session(self, session_id: str) -> None:
        """The web visitor's session row, created on first use."""
        self._insert_ignore(sessions, dict(id=session_id, runs_today=0), ["id"])

    def delete_session(self, session_id: str) -> None:
        """Delete a session and everything under it (goals, tasks, attempts, events...)."""
        with self.engine.begin() as conn:
            goal_ids = [r.id for r in conn.execute(select(goals.c.id).where(goals.c.session_id == session_id))]
            task_ids = [r.id for r in conn.execute(select(tasks.c.id).where(tasks.c.goal_id.in_(goal_ids)))]
            attempt_ids = [r.id for r in conn.execute(select(attempts.c.id)
                                                      .where(attempts.c.task_id.in_(task_ids)))]
            for table, column, ids in [(evidence, evidence.c.attempt_id, attempt_ids),
                                       (artifacts, artifacts.c.task_id, task_ids),
                                       (attempts, attempts.c.id, attempt_ids),
                                       (approvals, approvals.c.goal_id, goal_ids),
                                       (events, events.c.goal_id, goal_ids),
                                       (tasks, tasks.c.id, task_ids),
                                       (goals, goals.c.id, goal_ids)]:
                conn.execute(table.delete().where(column.in_(ids)))
            conn.execute(sessions.delete().where(sessions.c.id == session_id))

    def create_goal(self, session_id: str, text: str) -> str:
        gid = _id()
        with self.engine.begin() as conn:
            conn.execute(goals.insert().values(id=gid, session_id=session_id, text=text, status="running"))
        return gid

    def set_goal(self, goal_id: str, **values: Any) -> None:
        self._update(goals, goals.c.id == goal_id, **values)

    def goal(self, goal_id: str) -> dict | None:
        with self.engine.connect() as conn:
            row = conn.execute(select(goals).where(goals.c.id == goal_id)).first()
        return dict(row._mapping) if row else None

    def unfinished_goals(self) -> list[str]:
        with self.engine.connect() as conn:
            rows = conn.execute(select(goals.c.id).where(goals.c.status.in_(UNFINISHED))
                                .order_by(goals.c.created_at))
            return [r.id for r in rows]

    # ---------- tasks, attempts, evidence ----------

    def save_tasks(self, goal_id: str, planned: list[dict]) -> None:
        for position, t in enumerate(planned):
            self._insert_ignore(tasks, dict(
                id=f"{goal_id}:{t['id']}", goal_id=goal_id, key=t["id"], position=position,
                title=t["title"], tool=t["tool"], args=t["args"], depends_on=t["depends_on"],
                done_when=t["done_when"], status="pending"), ["id"])

    def set_task_status(self, goal_id: str, key: str, status: str) -> None:
        self._update(tasks, tasks.c.id == f"{goal_id}:{key}", status=status)

    def _attempt_where(self, goal_id: str, key: str, number: int):
        return (attempts.c.task_id == f"{goal_id}:{key}") & (attempts.c.number == number)

    def start_attempt(self, goal_id: str, key: str, number: int, reason: str | None = None) -> dict | None:
        """Record the attempt. Returns its saved output if it already ran, else None."""
        self._insert_ignore(attempts, dict(task_id=f"{goal_id}:{key}", number=number,
                                           status="running", reason=reason), ["task_id", "number"])
        with self.engine.connect() as conn:
            row = conn.execute(select(attempts.c.output)
                               .where(self._attempt_where(goal_id, key, number))).first()
        return row.output if row else None

    def finish_attempt(self, goal_id: str, key: str, number: int, *, status: str,
                       output: dict | None = None, error: str | None = None) -> None:
        self._update(attempts, self._attempt_where(goal_id, key, number), status=status,
                     output=output, error=error, ended_at=_now())

    def save_evidence(self, goal_id: str, key: str, number: int, results: list[dict]) -> None:
        with self.engine.connect() as conn:
            attempt_id = conn.execute(select(attempts.c.id)
                                      .where(self._attempt_where(goal_id, key, number))).scalar_one()
        for r in results:
            self._insert_ignore(evidence, dict(attempt_id=attempt_id, check_name=r["name"],
                                               passed=r["passed"], detail=r["detail"]),
                                ["attempt_id", "check_name"])

    # ---------- approvals and events ----------

    def request_approval(self, goal_id: str, kind: str, payload: dict) -> None:
        self._insert_ignore(approvals, dict(goal_id=goal_id, kind=kind, payload=payload),
                            ["goal_id", "kind"])

    def decide_approval(self, goal_id: str, kind: str, decision: str) -> None:
        self._update(approvals, (approvals.c.goal_id == goal_id) & (approvals.c.kind == kind),
                     decision=decision, decided_at=_now())

    def save_artifact(self, goal_id: str, key: str, filename: str, mime: str, content: bytes) -> None:
        """Keep a file the user approved (G7). Saving it again keeps one copy."""
        aid = str(uuid5(NAMESPACE_URL, f"resolute/{goal_id}/{key}/{filename}"))
        self._insert_ignore(artifacts, dict(id=aid, task_id=f"{goal_id}:{key}", filename=filename,
                                            mime=mime, content=content), ["id"])

    def artifact(self, goal_id: str, filename: str) -> dict | None:
        """A file this goal released, by name; None if there is none."""
        with self.engine.connect() as conn:
            row = conn.execute(select(artifacts).join(tasks, artifacts.c.task_id == tasks.c.id)
                               .where((tasks.c.goal_id == goal_id) & (artifacts.c.filename == filename))).first()
        return dict(row._mapping) if row else None

    def add_events(self, goal_id: str, step: int, new: list[dict]) -> list[dict]:
        """Save events before they are shown. Saving the same step again adds nothing."""
        for seq, e in enumerate(new):
            self._insert_ignore(events, dict(goal_id=goal_id, step=step, seq=seq, type=e["type"],
                                             data=e.get("data", {})), ["goal_id", "step", "seq"])
        with self.engine.connect() as conn:
            rows = conn.execute(select(events).where((events.c.goal_id == goal_id) & (events.c.step == step))
                                .order_by(events.c.seq))
            return [dict(r._mapping) for r in rows]

    def events(self, goal_id: str) -> list[dict]:
        with self.engine.connect() as conn:
            rows = conn.execute(select(events).where(events.c.goal_id == goal_id).order_by(events.c.id))
            return [dict(r._mapping) for r in rows]
