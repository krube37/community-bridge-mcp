"""Setup/reset command (REQ-16), separate from server startup.

    uv run python -m community_bridge.seed            # uses $COMMUNITY_BRIDGE_DB or data/community_bridge.db
    uv run python -m community_bridge.seed --db PATH

Deletes the database file and recreates it with the same synthetic data every time (all names are fictional).
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from community_bridge.db import SCHEMA, connect, db_path_from_env

log = logging.getLogger("community_bridge.seed")

NONPROFITS = [
    ("np1", "Community Bridge"),
    ("np2", "Harbor Relief Network"),
]
STAFF = [
    ("np1-cw", "np1", "Maya Patel", "case_worker"),
    ("np1-pm", "np1", "Daniel Okafor", "program_manager"),
    ("np1-fin", "np1", "Lena Fischer", "finance"),
    ("np2-cw", "np2", "Carlos Mendes", "case_worker"),
    ("np2-pm", "np2", "Priya Raman", "program_manager"),
    ("np2-fin", "np2", "Tom Nguyen", "finance"),
]
PARTICIPANTS = [
    ("np1-p1", "np1", "Alex Rivera"),
    ("np1-p2", "np1", "Jordan Lee"),
    ("np1-p3", "np1", "Sam Taylor"),
    ("np2-p1", "np2", "Morgan Blake"),
    ("np2-p2", "np2", "Casey Kim"),
    ("np2-p3", "np2", "Riley Brooks"),
]
FUNDS = [  # allocations in cents
    ("np1-fund-rent", "np1", "Emergency Rent Fund", 10_000_00),
    ("np1-fund-utilities", "np1", "Utility Relief Fund", 5_000_00),
    ("np2-fund-general", "np2", "General Assistance Fund", 8_000_00),
    ("np2-fund-transport", "np2", "Transportation Fund", 2_500_00),
]


def reset_database(path: str | Path) -> None:
    """Delete the database (and its WAL/SHM side files) and recreate it with the seed data."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    for suffix in ("", "-wal", "-shm", "-journal"):
        Path(f"{path}{suffix}").unlink(missing_ok=True)
    conn = connect(path)
    try:
        conn.execute("PRAGMA journal_mode = WAL")  # readers do not block the single writer
        conn.executescript(SCHEMA)
        conn.execute("BEGIN")
        conn.executemany("INSERT INTO nonprofits (id, name) VALUES (?, ?)", NONPROFITS)
        conn.executemany("INSERT INTO staff (id, nonprofit_id, name, role) VALUES (?, ?, ?, ?)", STAFF)
        conn.executemany("INSERT INTO participants (id, nonprofit_id, name) VALUES (?, ?, ?)", PARTICIPANTS)
        conn.executemany(
            "INSERT INTO funds (id, nonprofit_id, name, allocation_cents) VALUES (?, ?, ?, ?)", FUNDS
        )
        conn.execute("COMMIT")
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(description="Reset the Community Bridge database with synthetic seed data.")
    parser.add_argument("--db", default=db_path_from_env(), help="database file (default: %(default)s)")
    args = parser.parse_args(argv)
    reset_database(args.db)
    log.info("database reset: %s (%d nonprofits, %d staff, %d participants, %d funds)",
             args.db, len(NONPROFITS), len(STAFF), len(PARTICIPANTS), len(FUNDS))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
