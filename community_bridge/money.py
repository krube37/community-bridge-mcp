"""Exact money handling (REQ-06).

Amounts cross the interface as decimal strings ("300.00") and are stored as integer cents. Only integer arithmetic is used:
no float, so no binary rounding.
"""

from __future__ import annotations

import re

from community_bridge.errors import VALIDATION_ERROR, AppError

MAX_AMOUNT_CENTS = 100_000_00  # $100,000.00 per request (owner decision, SPEC open question 5)

# [0-9] rather than \d: \d also matches non-ASCII digits such as "٣".
_AMOUNT = re.compile(r"[0-9]+(\.[0-9]{1,2})?")


def parse_amount(value: object) -> int:
    """Return the amount in cents, or raise VALIDATION_ERROR. Accepts "300", "300.5", "300.50"."""
    if not isinstance(value, str) or not _AMOUNT.fullmatch(value):
        raise AppError(VALIDATION_ERROR, 'amount must be a decimal string with at most 2 decimals, e.g. "300.00"')
    whole, _, fraction = value.partition(".")
    if len(whole) > 9:  # far above the cap; stops absurdly long numbers before any arithmetic
        raise AppError(VALIDATION_ERROR, "amount is larger than the 100000.00 maximum")
    cents = int(whole) * 100 + int(fraction.ljust(2, "0"))
    if cents <= 0:
        raise AppError(VALIDATION_ERROR, "amount must be greater than 0.00")
    if cents > MAX_AMOUNT_CENTS:
        raise AppError(VALIDATION_ERROR, "amount is larger than the 100000.00 maximum")
    return cents


def format_cents(cents: int) -> str:
    """12345 -> "123.45". Amounts in this system are never negative."""
    return f"{cents // 100}.{cents % 100:02d}"
