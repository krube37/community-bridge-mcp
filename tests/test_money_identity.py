"""REQ-06 money parsing/formatting, REQ-01 identity resolution, REQ-16 reset."""

from __future__ import annotations

import pytest

from community_bridge.errors import VALIDATION_ERROR
from community_bridge.identity import resolve_caller
from community_bridge.money import format_cents, parse_amount
from community_bridge.seed import reset_database
from tests.conftest import raises_code


@pytest.mark.parametrize("text,cents", [
    ("300", 30000), ("300.5", 30050), ("300.50", 30050), ("0.01", 1), ("100000.00", 10_000_000), ("007.10", 710),
])
def test_req06_valid_amounts_become_integer_cents(text, cents):
    assert parse_amount(text) == cents


@pytest.mark.parametrize("value", [
    "0", "0.00", "-5", "10.001", "abc", "1e3", " 5", "5 ", "", "1,000.00", "100000.01", "99999999999",
    "٣٠٠", 300, 300.0, None,
])
def test_req06_invalid_amounts_are_rejected(value):
    raises_code(VALIDATION_ERROR, parse_amount, value)


def test_req06_format_cents():
    assert format_cents(0) == "0.00"
    assert format_cents(970000) == "9700.00"
    assert format_cents(5) == "0.05"


def test_req01_known_staff_resolve_to_role_and_nonprofit(conn):
    who = resolve_caller(conn, "np2-fin")
    assert (who.staff_id, who.role, who.nonprofit_id) == ("np2-fin", "finance", "np2")


@pytest.mark.parametrize("staff_id", [None, "", "   ", "nobody", "NP1-CW", "np1-cw' OR '1'='1"])
def test_req01_missing_or_unknown_staff_resolve_to_none(conn, staff_id):
    assert resolve_caller(conn, staff_id) is None


def test_req16_reset_recreates_the_same_seed(db_path, conn, staff):
    from community_bridge import service
    from tests.conftest import new_request
    new_request(conn, staff["np1-cw"])
    conn.close()
    reset_database(db_path)
    from community_bridge.db import connect
    c = connect(db_path)
    try:
        assert c.execute("SELECT COUNT(*) FROM requests").fetchone()[0] == 0
        counts = [c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                  for t in ("nonprofits", "staff", "participants", "funds")]
        assert counts == [2, 6, 6, 4]
        assert service.get_funding_summary(c, resolve_caller(c, "np1-pm")).totals.available == "15000.00"
    finally:
        c.close()
