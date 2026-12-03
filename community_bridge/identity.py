"""Caller identity (REQ-01, REQ-04).

The caller is the fixture staff member named by STAFF_ID, resolved on the server to role and nonprofit. Nothing a client
sends can change it: no tool takes an identity, role or nonprofit argument.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

CASE_WORKER = "case_worker"
PROGRAM_MANAGER = "program_manager"
FINANCE = "finance"


@dataclass(frozen=True)
class Caller:
    staff_id: str
    name: str
    role: str
    nonprofit_id: str
    nonprofit_name: str


def resolve_caller(conn: sqlite3.Connection, staff_id: str | None) -> Caller | None:
    """The staff member for staff_id, or None when it is missing or unknown."""
    if not staff_id or not staff_id.strip():
        return None
    row = conn.execute(
        """SELECT s.id, s.name, s.role, s.nonprofit_id, n.name AS nonprofit_name
           FROM staff s JOIN nonprofits n ON n.id = s.nonprofit_id
           WHERE s.id = ?""",
        (staff_id.strip(),),
    ).fetchone()
    if row is None:
        return None
    return Caller(row["id"], row["name"], row["role"], row["nonprofit_id"], row["nonprofit_name"])
