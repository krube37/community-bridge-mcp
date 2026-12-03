"""Shared fixtures: every test gets its own freshly seeded database file."""

from __future__ import annotations

import sqlite3

import pytest

from community_bridge import service
from community_bridge.db import connect
from community_bridge.errors import AppError
from community_bridge.identity import Caller, resolve_caller
from community_bridge.seed import reset_database


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "community_bridge.db"
    reset_database(path)
    return path


@pytest.fixture
def conn(db_path):
    c = connect(db_path)
    yield c
    c.close()


@pytest.fixture
def staff(conn) -> dict[str, Caller]:
    """Every fixture identity, resolved the way the server resolves STAFF_ID."""
    ids = ["np1-cw", "np1-pm", "np1-fin", "np2-cw", "np2-pm", "np2-fin"]
    return {sid: resolve_caller(conn, sid) for sid in ids}


def raises_code(code: str, fn, *args, **kwargs) -> AppError:
    """Call fn and assert it raises AppError with this code."""
    with pytest.raises(AppError) as info:
        fn(*args, **kwargs)
    assert info.value.code == code, f"expected {code}, got {info.value.code}: {info.value.message}"
    return info.value


def snapshot(conn: sqlite3.Connection) -> tuple[list[tuple], list[tuple]]:
    """All requests and audit rows, to prove a failed call changed nothing."""
    requests = [tuple(r) for r in conn.execute("SELECT * FROM requests ORDER BY id").fetchall()]
    audit = [tuple(r) for r in conn.execute("SELECT * FROM audit_log ORDER BY id").fetchall()]
    return requests, audit


def new_request(conn, cw: Caller, amount: str = "300.00", fund_id: str | None = None, participant_id: str | None = None):
    np = cw.nonprofit_id
    return service.create_request(
        conn, cw,
        participant_id=participant_id or f"{np}-p1",
        fund_id=fund_id or ("np1-fund-rent" if np == "np1" else "np2-fund-general"),
        purpose="rent", description="Rent for March", amount=amount,
    )


def fund(conn, caller: Caller, fund_id: str):
    return service.get_funding_summary(conn, caller, fund_id).funds[0]
