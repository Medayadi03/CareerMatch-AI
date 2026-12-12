"""Where accounts, sessions and per-account items live.

PostgresAccounts when DATABASE_URL is set (the normal Docker run): accounts survive
restarts. MemoryAccounts otherwise (tests, backend run alone): same contract, lost at
restart. Session tokens are never stored: only their SHA-256, so a database dump does not
let anyone sign in. Deleting a user deletes its sessions and items (ON DELETE CASCADE).
"""

import json
import threading
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Literal, Protocol

import psycopg

SessionKind = Literal["session", "token"]


class AccountStoreUnavailable(RuntimeError):
    """The accounts database cannot be reached: the API answers 503, never a stack."""


@dataclass(frozen=True)
class AccountRecord:
    id: str
    email: str
    name: str | None
    password_hash: str
    created_at: datetime
    failed_attempts: int = 0
    locked_until: datetime | None = None


@dataclass(frozen=True)
class SessionRecord:
    token_hash: str
    user_id: str
    kind: SessionKind
    created_at: datetime
    expires_at: datetime


class AccountRepository(Protocol):
    def create(self, account: AccountRecord) -> bool:
        """False when the e-mail is already used."""
        ...

    def by_email(self, email: str) -> AccountRecord | None: ...

    def by_id(self, user_id: str) -> AccountRecord | None: ...

    def record_attempt(
        self, user_id: str, failed_attempts: int, locked_until: datetime | None
    ) -> None: ...

    def set_password_hash(self, user_id: str, password_hash: str) -> None: ...

    def delete_user(self, user_id: str) -> None: ...

    def add_session(self, session: SessionRecord) -> None: ...

    def session(self, token_hash: str) -> SessionRecord | None: ...

    def drop_session(self, token_hash: str) -> None: ...

    def drop_sessions(self, user_id: str, kind: SessionKind) -> None: ...

    def drop_expired(self, now: datetime) -> None: ...

    def items(self, user_id: str, kind: str) -> list[dict[str, Any]]:
        """Newest first."""
        ...

    def put_item(self, user_id: str, kind: str, key: str, payload: dict[str, Any]) -> None: ...

    def drop_item(self, user_id: str, kind: str, key: str) -> bool: ...

    def count_items(self, user_id: str, kind: str) -> int: ...


class MemoryAccounts:
    def __init__(self) -> None:
        self._users: dict[str, AccountRecord] = {}
        self._sessions: dict[str, SessionRecord] = {}
        self._items: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
        self._lock = threading.Lock()

    def create(self, account: AccountRecord) -> bool:
        with self._lock:
            if any(user.email == account.email for user in self._users.values()):
                return False
            self._users[account.id] = account
            return True

    def by_email(self, email: str) -> AccountRecord | None:
        with self._lock:
            return next((u for u in self._users.values() if u.email == email), None)

    def by_id(self, user_id: str) -> AccountRecord | None:
        with self._lock:
            return self._users.get(user_id)

    def record_attempt(
        self, user_id: str, failed_attempts: int, locked_until: datetime | None
    ) -> None:
        with self._lock:
            if user_id in self._users:
                self._users[user_id] = replace(
                    self._users[user_id], failed_attempts=failed_attempts, locked_until=locked_until
                )

    def set_password_hash(self, user_id: str, password_hash: str) -> None:
        with self._lock:
            if user_id in self._users:
                self._users[user_id] = replace(self._users[user_id], password_hash=password_hash)

    def delete_user(self, user_id: str) -> None:
        with self._lock:
            self._users.pop(user_id, None)
            self._sessions = {k: s for k, s in self._sessions.items() if s.user_id != user_id}
            self._items = {k: v for k, v in self._items.items() if k[0] != user_id}

    def add_session(self, session: SessionRecord) -> None:
        with self._lock:
            self._sessions[session.token_hash] = session

    def session(self, token_hash: str) -> SessionRecord | None:
        with self._lock:
            return self._sessions.get(token_hash)

    def drop_session(self, token_hash: str) -> None:
        with self._lock:
            self._sessions.pop(token_hash, None)

    def drop_sessions(self, user_id: str, kind: SessionKind) -> None:
        with self._lock:
            self._sessions = {
                k: s
                for k, s in self._sessions.items()
                if not (s.user_id == user_id and s.kind == kind)
            }

    def drop_expired(self, now: datetime) -> None:
        with self._lock:
            self._sessions = {k: s for k, s in self._sessions.items() if s.expires_at > now}

    def items(self, user_id: str, kind: str) -> list[dict[str, Any]]:
        with self._lock:
            return list(reversed(self._items.get((user_id, kind), {}).values()))

    def put_item(self, user_id: str, kind: str, key: str, payload: dict[str, Any]) -> None:
        with self._lock:
            bucket = self._items.setdefault((user_id, kind), {})
            bucket.pop(key, None)  # re-inserted last: newest
            bucket[key] = payload

    def drop_item(self, user_id: str, kind: str, key: str) -> bool:
        with self._lock:
            return self._items.get((user_id, kind), {}).pop(key, None) is not None

    def count_items(self, user_id: str, kind: str) -> int:
        with self._lock:
            return len(self._items.get((user_id, kind), {}))


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    name TEXT,
    password_hash TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    locked_until TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('session', 'token')),
    created_at TIMESTAMPTZ NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_user ON sessions (user_id);
CREATE TABLE IF NOT EXISTS user_items (
    user_id TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    key TEXT NOT NULL,
    payload JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, kind, key)
);
"""

Row = tuple[Any, ...]


def _account(row: Row | None) -> AccountRecord | None:
    return AccountRecord(*row) if row else None


class PostgresAccounts:
    """One short connection per call, like the CV repository (a few requests per user)."""

    COLUMNS = "id, email, name, password_hash, created_at, failed_attempts, locked_until"

    def __init__(self, url: str, timeout_seconds: float = 5) -> None:
        self.url = url
        self.timeout = int(max(1, timeout_seconds))
        self._schema_ready = False

    def _run(self, query: str, params: tuple[Any, ...] = ()) -> tuple[list[Row], int]:
        """Rows (empty for a write) and the number of rows changed."""
        try:
            with psycopg.connect(
                self.url, connect_timeout=self.timeout, autocommit=True
            ) as connection:
                if not self._schema_ready:
                    connection.execute(SCHEMA)
                    self._schema_ready = True
                cursor = connection.execute(query.encode(), params)
                return (cursor.fetchall() if cursor.description else []), cursor.rowcount
        except psycopg.errors.UniqueViolation:
            raise
        except psycopg.Error as error:
            raise AccountStoreUnavailable(type(error).__name__) from None

    def _one(self, query: str, params: tuple[Any, ...]) -> Row | None:
        rows, _ = self._run(query, params)
        return rows[0] if rows else None

    def create(self, account: AccountRecord) -> bool:
        try:
            self._run(
                f"INSERT INTO users ({self.COLUMNS}) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (
                    account.id,
                    account.email,
                    account.name,
                    account.password_hash,
                    account.created_at,
                    account.failed_attempts,
                    account.locked_until,
                ),
            )
        except psycopg.errors.UniqueViolation:
            return False
        return True

    def by_email(self, email: str) -> AccountRecord | None:
        return _account(self._one(f"SELECT {self.COLUMNS} FROM users WHERE email = %s", (email,)))

    def by_id(self, user_id: str) -> AccountRecord | None:
        return _account(self._one(f"SELECT {self.COLUMNS} FROM users WHERE id = %s", (user_id,)))

    def record_attempt(
        self, user_id: str, failed_attempts: int, locked_until: datetime | None
    ) -> None:
        self._run(
            "UPDATE users SET failed_attempts = %s, locked_until = %s WHERE id = %s",
            (failed_attempts, locked_until, user_id),
        )

    def set_password_hash(self, user_id: str, password_hash: str) -> None:
        self._run("UPDATE users SET password_hash = %s WHERE id = %s", (password_hash, user_id))

    def delete_user(self, user_id: str) -> None:
        self._run("DELETE FROM users WHERE id = %s", (user_id,))

    def add_session(self, session: SessionRecord) -> None:
        self._run(
            "INSERT INTO sessions (token_hash, user_id, kind, created_at, expires_at) "
            "VALUES (%s, %s, %s, %s, %s)",
            (
                session.token_hash,
                session.user_id,
                session.kind,
                session.created_at,
                session.expires_at,
            ),
        )

    def session(self, token_hash: str) -> SessionRecord | None:
        row = self._one(
            "SELECT token_hash, user_id, kind, created_at, expires_at FROM sessions "
            "WHERE token_hash = %s",
            (token_hash,),
        )
        return SessionRecord(*row) if row else None

    def drop_session(self, token_hash: str) -> None:
        self._run("DELETE FROM sessions WHERE token_hash = %s", (token_hash,))

    def drop_sessions(self, user_id: str, kind: SessionKind) -> None:
        self._run("DELETE FROM sessions WHERE user_id = %s AND kind = %s", (user_id, kind))

    def drop_expired(self, now: datetime) -> None:
        self._run("DELETE FROM sessions WHERE expires_at <= %s", (now,))

    def items(self, user_id: str, kind: str) -> list[dict[str, Any]]:
        rows, _ = self._run(
            "SELECT payload FROM user_items WHERE user_id = %s AND kind = %s "
            "ORDER BY created_at DESC",
            (user_id, kind),
        )
        return [row[0] for row in rows if isinstance(row[0], dict)]

    def put_item(self, user_id: str, kind: str, key: str, payload: dict[str, Any]) -> None:
        self._run(
            "INSERT INTO user_items (user_id, kind, key, payload) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (user_id, kind, key) DO UPDATE SET payload = EXCLUDED.payload, "
            "created_at = now()",
            (user_id, kind, key, json.dumps(payload, ensure_ascii=False)),
        )

    def drop_item(self, user_id: str, kind: str, key: str) -> bool:
        _, changed = self._run(
            "DELETE FROM user_items WHERE user_id = %s AND kind = %s AND key = %s",
            (user_id, kind, key),
        )
        return changed > 0

    def count_items(self, user_id: str, kind: str) -> int:
        row = self._one(
            "SELECT count(*) FROM user_items WHERE user_id = %s AND kind = %s", (user_id, kind)
        )
        return int(row[0]) if row else 0
