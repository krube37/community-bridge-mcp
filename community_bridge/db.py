"""SQLite storage (SPEC §3).

Connections run in autocommit mode (isolation_level=None) so transactions are explicit: every write goes through
write_transaction(), which starts with BEGIN IMMEDIATE. That takes the database write lock BEFORE the checks are read, so two
writers can never both act on the same stale view (REQ-07, REQ-11).
"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

DEFAULT_DB_PATH = "data/community_bridge.db"

SCHEMA = """
CREATE TABLE nonprofits (
    id   TEXT PRIMARY KEY,
    name TEXT NOT NULL
);
CREATE TABLE staff (
    id           TEXT PRIMARY KEY,
    nonprofit_id TEXT NOT NULL REFERENCES nonprofits(id),
    name         TEXT NOT NULL,
    role         TEXT NOT NULL CHECK (role IN ('case_worker', 'program_manager', 'finance'))
);
CREATE TABLE participants (
    id           TEXT PRIMARY KEY,
    nonprofit_id TEXT NOT NULL REFERENCES nonprofits(id),
    name         TEXT NOT NULL
);
CREATE TABLE funds (
    id               TEXT PRIMARY KEY,
    nonprofit_id     TEXT NOT NULL REFERENCES nonprofits(id),
    name             TEXT NOT NULL,
    allocation_cents INTEGER NOT NULL CHECK (allocation_cents > 0)
);
CREATE TABLE requests (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    nonprofit_id      TEXT NOT NULL REFERENCES nonprofits(id),
    participant_id    TEXT NOT NULL REFERENCES participants(id),
    fund_id           TEXT NOT NULL REFERENCES funds(id),
    purpose           TEXT NOT NULL CHECK (purpose IN ('rent', 'utilities', 'transportation', 'other')),
    description       TEXT NOT NULL,
    amount_cents      INTEGER NOT NULL CHECK (amount_cents > 0),
    status            TEXT NOT NULL CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED', 'PAID')),
    created_by        TEXT NOT NULL REFERENCES staff(id),
    created_at        TEXT NOT NULL,
    decided_by        TEXT REFERENCES staff(id),
    decided_at        TEXT,
    reject_reason     TEXT,
    paid_by           TEXT REFERENCES staff(id),
    paid_at           TEXT,
    payment_reference TEXT UNIQUE,
    idempotency_key   TEXT
);
CREATE INDEX requests_by_fund_status ON requests (fund_id, status);
-- REQ-18: a key is unique per caller; the backstop if two creates ever raced past the in-transaction lookup.
CREATE UNIQUE INDEX requests_idempotency ON requests (nonprofit_id, created_by, idempotency_key)
    WHERE idempotency_key IS NOT NULL;
CREATE TABLE audit_log (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id     INTEGER NOT NULL REFERENCES requests(id),
    from_status    TEXT,
    to_status      TEXT NOT NULL,
    actor_staff_id TEXT NOT NULL REFERENCES staff(id),
    at             TEXT NOT NULL
);
"""


def db_path_from_env() -> str:
    return os.environ.get("COMMUNITY_BRIDGE_DB", DEFAULT_DB_PATH)


def connect(path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=10.0, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn


@contextmanager
def write_transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """BEGIN IMMEDIATE ... COMMIT; any exception rolls everything back."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
