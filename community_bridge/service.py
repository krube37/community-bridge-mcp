"""Business rules (SPEC §2, §5). The MCP layer is a thin wrapper around these functions.

Check order for every operation: role (FORBIDDEN) -> input (VALIDATION_ERROR) -> record in the caller's nonprofit
(NOT_FOUND) -> state (INVALID_TRANSITION) -> funds (INSUFFICIENT_FUNDS). Identity is checked by the caller of these functions
(a Caller exists only for a known STAFF_ID).

Every state change runs inside write_transaction() (BEGIN IMMEDIATE) and uses a conditional update
(... WHERE status = <expected>), then writes one audit row. Any AppError raised inside rolls the whole transaction back.
Fund balances are computed from the requests table, never stored, so committed/paid/available cannot drift.
"""

from __future__ import annotations

import re
import secrets
import sqlite3
from datetime import UTC, datetime

from community_bridge.db import write_transaction
from community_bridge.errors import (
    FORBIDDEN,
    IDEMPOTENCY_CONFLICT,
    INSUFFICIENT_FUNDS,
    INVALID_TRANSITION,
    NOT_FOUND,
    VALIDATION_ERROR,
    AppError,
)
from community_bridge.identity import CASE_WORKER, FINANCE, PROGRAM_MANAGER, Caller
from community_bridge.models import (
    Fund,
    FundBalance,
    FundingSummary,
    FundList,
    Participant,
    ParticipantList,
    Request,
    RequestList,
    Totals,
    WhoAmI,
)
from community_bridge.money import format_cents, parse_amount

PENDING, APPROVED, REJECTED, PAID = "PENDING", "APPROVED", "REJECTED", "PAID"
STATUSES = (PENDING, APPROVED, REJECTED, PAID)
PURPOSES = ("rent", "utilities", "transportation", "other")
MAX_TEXT = 500
MAX_LIST = 200
IDEMPOTENCY_KEY = re.compile(r"[A-Za-z0-9._:-]{1,100}")  # REQ-18; a UUID fits


# ---------------------------------------------------------------- helpers

def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _require_role(caller: Caller, *roles: str) -> None:
    if caller.role not in roles:
        raise AppError(FORBIDDEN, f"role {caller.role} may not do this")


def _to_request(row: sqlite3.Row) -> Request:
    return Request(
        id=row["id"], participant_id=row["participant_id"], fund_id=row["fund_id"], purpose=row["purpose"],
        description=row["description"], amount=format_cents(row["amount_cents"]), status=row["status"],
        created_by=row["created_by"], created_at=row["created_at"], decided_by=row["decided_by"],
        decided_at=row["decided_at"], reject_reason=row["reject_reason"], paid_by=row["paid_by"],
        paid_at=row["paid_at"], payment_reference=row["payment_reference"],
        idempotency_key=row["idempotency_key"],
    )


def _load_request(conn: sqlite3.Connection, caller: Caller, request_id: int) -> sqlite3.Row:
    """The request if it belongs to the caller's nonprofit; anything else is NOT_FOUND (REQ-02)."""
    row = conn.execute(
        "SELECT * FROM requests WHERE id = ? AND nonprofit_id = ?", (request_id, caller.nonprofit_id)
    ).fetchone()
    if row is None:
        raise AppError(NOT_FOUND, f"request {request_id} not found")
    return row


def _fund_totals(conn: sqlite3.Connection, fund_id: str) -> tuple[int, int, int]:
    """(allocation, committed, paid) in cents for one fund."""
    row = conn.execute(
        """SELECT f.allocation_cents,
                  COALESCE(SUM(CASE WHEN r.status = 'APPROVED' THEN r.amount_cents END), 0) AS committed,
                  COALESCE(SUM(CASE WHEN r.status = 'PAID' THEN r.amount_cents END), 0) AS paid
           FROM funds f LEFT JOIN requests r ON r.fund_id = f.id
           WHERE f.id = ? GROUP BY f.id""",
        (fund_id,),
    ).fetchone()
    return row["allocation_cents"], row["committed"], row["paid"]


def _audit(conn: sqlite3.Connection, request_id: int, from_status: str | None, to_status: str,
           caller: Caller, at: str) -> None:
    conn.execute(
        "INSERT INTO audit_log (request_id, from_status, to_status, actor_staff_id, at) VALUES (?, ?, ?, ?, ?)",
        (request_id, from_status, to_status, caller.staff_id, at),
    )


def _invalid_transition(row: sqlite3.Row, action: str) -> AppError:
    details = {"current_status": row["status"]}
    if row["payment_reference"]:
        details["payment_reference"] = row["payment_reference"]
    return AppError(INVALID_TRANSITION, f"cannot {action} a request that is {row['status']}", details)


# ---------------------------------------------------------------- reads (all roles, REQ-12)

def whoami(caller: Caller) -> WhoAmI:
    return WhoAmI(staff_id=caller.staff_id, name=caller.name, role=caller.role,
                  nonprofit_id=caller.nonprofit_id, nonprofit_name=caller.nonprofit_name)


def list_participants(conn: sqlite3.Connection, caller: Caller) -> ParticipantList:
    rows = conn.execute(
        "SELECT id, name FROM participants WHERE nonprofit_id = ? ORDER BY id", (caller.nonprofit_id,)
    ).fetchall()
    return ParticipantList(participants=[Participant(id=r["id"], name=r["name"]) for r in rows])


def list_funds(conn: sqlite3.Connection, caller: Caller) -> FundList:
    rows = conn.execute(
        "SELECT id, name, allocation_cents FROM funds WHERE nonprofit_id = ? ORDER BY id", (caller.nonprofit_id,)
    ).fetchall()
    return FundList(funds=[Fund(id=r["id"], name=r["name"], allocation=format_cents(r["allocation_cents"]))
                           for r in rows])


def get_request(conn: sqlite3.Connection, caller: Caller, request_id: int) -> Request:
    return _to_request(_load_request(conn, caller, request_id))


def list_requests(conn: sqlite3.Connection, caller: Caller, status: str | None = None) -> RequestList:
    if status is not None and status not in STATUSES:
        raise AppError(VALIDATION_ERROR, f"status must be one of {', '.join(STATUSES)}")
    sql = "SELECT * FROM requests WHERE nonprofit_id = ?"
    params: list[object] = [caller.nonprofit_id]
    if status is not None:
        sql += " AND status = ?"
        params.append(status)
    sql += " ORDER BY id LIMIT ?"
    params.append(MAX_LIST)
    return RequestList(requests=[_to_request(r) for r in conn.execute(sql, params).fetchall()])


def get_funding_summary(conn: sqlite3.Connection, caller: Caller, fund_id: str | None = None) -> FundingSummary:
    sql = """SELECT f.id, f.name, f.allocation_cents,
                    COALESCE(SUM(CASE WHEN r.status = 'APPROVED' THEN r.amount_cents END), 0) AS committed,
                    COALESCE(SUM(CASE WHEN r.status = 'PAID' THEN r.amount_cents END), 0) AS paid
             FROM funds f LEFT JOIN requests r ON r.fund_id = f.id
             WHERE f.nonprofit_id = ?"""
    params: list[object] = [caller.nonprofit_id]
    if fund_id is not None:
        sql += " AND f.id = ?"
        params.append(fund_id)
    rows = conn.execute(sql + " GROUP BY f.id ORDER BY f.id", params).fetchall()
    if fund_id is not None and not rows:
        raise AppError(NOT_FOUND, f"fund {fund_id} not found")
    funds, totals = [], [0, 0, 0]
    for r in rows:
        allocation, committed, paid = r["allocation_cents"], r["committed"], r["paid"]
        funds.append(FundBalance(fund_id=r["id"], name=r["name"], allocation=format_cents(allocation),
                                 committed=format_cents(committed), paid=format_cents(paid),
                                 available=format_cents(allocation - committed - paid)))
        totals = [totals[0] + allocation, totals[1] + committed, totals[2] + paid]
    return FundingSummary(funds=funds, totals=Totals(
        allocation=format_cents(totals[0]), committed=format_cents(totals[1]), paid=format_cents(totals[2]),
        available=format_cents(totals[0] - totals[1] - totals[2])))


# ---------------------------------------------------------------- writes

def create_request(conn: sqlite3.Connection, caller: Caller, participant_id: str, fund_id: str, purpose: str,
                   description: str, amount: str, idempotency_key: str | None = None) -> Request:
    """REQ-05: case workers create a PENDING request; nothing is reserved.

    REQ-18: with an idempotency_key, a repeat with the same details returns the original request (no new row, no audit);
    the same key with different details is IDEMPOTENCY_CONFLICT. The lookup runs inside the write transaction, so two
    concurrent repeats cannot both insert.
    """
    _require_role(caller, CASE_WORKER)
    if purpose not in PURPOSES:
        raise AppError(VALIDATION_ERROR, f"purpose must be one of {', '.join(PURPOSES)}")
    description = (description or "").strip()
    if not 1 <= len(description) <= MAX_TEXT:
        raise AppError(VALIDATION_ERROR, f"description must be 1-{MAX_TEXT} characters")
    amount_cents = parse_amount(amount)
    if idempotency_key is not None and not IDEMPOTENCY_KEY.fullmatch(idempotency_key):
        raise AppError(VALIDATION_ERROR, "idempotency_key must be 1-100 characters: letters, digits, - _ . :")
    with write_transaction(conn):
        if idempotency_key is not None:
            earlier = conn.execute(
                "SELECT * FROM requests WHERE nonprofit_id = ? AND created_by = ? AND idempotency_key = ?",
                (caller.nonprofit_id, caller.staff_id, idempotency_key),
            ).fetchone()
            if earlier is not None:
                same = (earlier["participant_id"], earlier["fund_id"], earlier["purpose"], earlier["description"],
                        earlier["amount_cents"]) == (participant_id, fund_id, purpose, description, amount_cents)
                if not same:
                    raise AppError(IDEMPOTENCY_CONFLICT, "idempotency_key was already used with different details",
                                   {"request_id": str(earlier["id"])})
                return _to_request(earlier)  # replay: the original request, nothing written
        if conn.execute("SELECT 1 FROM participants WHERE id = ? AND nonprofit_id = ?",
                        (participant_id, caller.nonprofit_id)).fetchone() is None:
            raise AppError(NOT_FOUND, f"participant {participant_id} not found")
        if conn.execute("SELECT 1 FROM funds WHERE id = ? AND nonprofit_id = ?",
                        (fund_id, caller.nonprofit_id)).fetchone() is None:
            raise AppError(NOT_FOUND, f"fund {fund_id} not found")
        now = _now()
        cur = conn.execute(
            """INSERT INTO requests (nonprofit_id, participant_id, fund_id, purpose, description, amount_cents,
                                     status, created_by, created_at, idempotency_key)
               VALUES (?, ?, ?, ?, ?, ?, 'PENDING', ?, ?, ?)""",
            (caller.nonprofit_id, participant_id, fund_id, purpose, description, amount_cents,
             caller.staff_id, now, idempotency_key),
        )
        request_id = cur.lastrowid
        _audit(conn, request_id, None, PENDING, caller, now)
        row = _load_request(conn, caller, request_id)
    return _to_request(row)


def approve_request(conn: sqlite3.Connection, caller: Caller, request_id: int) -> Request:
    """REQ-07/REQ-11: PENDING -> APPROVED only if the fund can cover it, in one BEGIN IMMEDIATE transaction."""
    _require_role(caller, PROGRAM_MANAGER)
    with write_transaction(conn):
        row = _load_request(conn, caller, request_id)
        if row["status"] != PENDING:
            raise _invalid_transition(row, "approve")
        allocation, committed, paid = _fund_totals(conn, row["fund_id"])
        available = allocation - committed - paid
        if available < row["amount_cents"]:
            raise AppError(INSUFFICIENT_FUNDS, "the fund does not have enough available money",
                           {"available": format_cents(available), "amount": format_cents(row["amount_cents"])})
        now = _now()
        cur = conn.execute(
            """UPDATE requests SET status = 'APPROVED', decided_by = ?, decided_at = ?
               WHERE id = ? AND nonprofit_id = ? AND status = 'PENDING'""",
            (caller.staff_id, now, request_id, caller.nonprofit_id),
        )
        if cur.rowcount != 1:  # cannot happen while we hold the write lock; kept as a guard
            raise _invalid_transition(_load_request(conn, caller, request_id), "approve")
        _audit(conn, request_id, PENDING, APPROVED, caller, now)
        row = _load_request(conn, caller, request_id)
    return _to_request(row)


def reject_request(conn: sqlite3.Connection, caller: Caller, request_id: int, reason: str | None = None) -> Request:
    """REQ-08: PENDING -> REJECTED with an optional reason; funding unchanged."""
    _require_role(caller, PROGRAM_MANAGER)
    if reason is not None:
        reason = reason.strip() or None
        if reason is not None and len(reason) > MAX_TEXT:
            raise AppError(VALIDATION_ERROR, f"reason must be at most {MAX_TEXT} characters")
    with write_transaction(conn):
        row = _load_request(conn, caller, request_id)
        if row["status"] != PENDING:
            raise _invalid_transition(row, "reject")
        now = _now()
        cur = conn.execute(
            """UPDATE requests SET status = 'REJECTED', decided_by = ?, decided_at = ?, reject_reason = ?
               WHERE id = ? AND nonprofit_id = ? AND status = 'PENDING'""",
            (caller.staff_id, now, reason, request_id, caller.nonprofit_id),
        )
        if cur.rowcount != 1:
            raise _invalid_transition(_load_request(conn, caller, request_id), "reject")
        _audit(conn, request_id, PENDING, REJECTED, caller, now)
        row = _load_request(conn, caller, request_id)
    return _to_request(row)


def record_payment(conn: sqlite3.Connection, caller: Caller, request_id: int) -> Request:
    """REQ-09/REQ-10: APPROVED -> PAID once; the amount moves from committed to paid (available unchanged)."""
    _require_role(caller, FINANCE)
    with write_transaction(conn):
        row = _load_request(conn, caller, request_id)
        if row["status"] != APPROVED:
            raise _invalid_transition(row, "pay")
        now = _now()
        reference = "PAY-" + secrets.token_hex(6).upper()
        cur = conn.execute(
            """UPDATE requests SET status = 'PAID', paid_by = ?, paid_at = ?, payment_reference = ?
               WHERE id = ? AND nonprofit_id = ? AND status = 'APPROVED'""",
            (caller.staff_id, now, reference, request_id, caller.nonprofit_id),
        )
        if cur.rowcount != 1:
            raise _invalid_transition(_load_request(conn, caller, request_id), "pay")
        _audit(conn, request_id, APPROVED, PAID, caller, now)
        row = _load_request(conn, caller, request_id)
    return _to_request(row)
