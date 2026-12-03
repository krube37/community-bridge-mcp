"""Competing approvals (REQ-11, AC-12, AC-13).

Each thread has its own SQLite connection, like separate server processes. A barrier releases them at the same moment.
approve_request takes the write lock first (BEGIN IMMEDIATE), so the threads run one at a time: the first one through
sees enough money and approves; every later one re-reads the fund inside its own transaction and finds too little.
"""

from __future__ import annotations

import threading

from community_bridge import service
from community_bridge.db import connect
from community_bridge.errors import AppError
from community_bridge.seed import reset_database
from tests.conftest import fund, new_request

THREADS = 10


def approve_in_parallel(db_path, caller, request_ids):
    """Approve each request id from its own thread and connection, all released together; return outcomes."""
    barrier = threading.Barrier(len(request_ids))
    outcomes: list[str] = [""] * len(request_ids)

    def worker(i: int, request_id: int) -> None:
        conn = connect(db_path)
        try:
            barrier.wait()
            service.approve_request(conn, caller, request_id)
            outcomes[i] = "APPROVED"
        except AppError as err:
            outcomes[i] = err.code
        finally:
            conn.close()

    threads = [threading.Thread(target=worker, args=(i, rid)) for i, rid in enumerate(request_ids)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    return outcomes


def test_ac12_req11_competing_approvals_for_the_last_funds_never_overspend(db_path, staff):
    cw, pm = staff["np2-cw"], staff["np2-pm"]
    for _ in range(5):  # several rounds on a fresh database, so a lucky thread ordering cannot hide a race
        reset_database(db_path)
        conn = connect(db_path)
        try:
            service.approve_request(conn, pm, new_request(conn, cw, "2000.00", fund_id="np2-fund-transport").id)
            assert fund(conn, pm, "np2-fund-transport").available == "500.00"
            ids = [new_request(conn, cw, "300.00", fund_id="np2-fund-transport").id for _ in range(THREADS)]

            outcomes = approve_in_parallel(db_path, pm, ids)

            assert outcomes.count("APPROVED") == 1, outcomes
            assert outcomes.count("INSUFFICIENT_FUNDS") == THREADS - 1, outcomes
            f = fund(conn, pm, "np2-fund-transport")
            assert (f.committed, f.available) == ("2300.00", "200.00")
            statuses = [service.get_request(conn, pm, rid).status for rid in ids]
            assert statuses.count("APPROVED") == 1 and statuses.count("PENDING") == THREADS - 1
        finally:
            conn.close()


def test_ac13_req10_req11_parallel_approvals_of_the_same_request_succeed_once(db_path, conn, staff):
    cw, pm = staff["np1-cw"], staff["np1-pm"]
    req = new_request(conn, cw, "300.00")

    outcomes = approve_in_parallel(db_path, pm, [req.id] * THREADS)

    assert outcomes.count("APPROVED") == 1, outcomes
    assert outcomes.count("INVALID_TRANSITION") == THREADS - 1, outcomes
    assert fund(conn, pm, "np1-fund-rent").committed == "300.00"
    audit = conn.execute("SELECT COUNT(*) FROM audit_log WHERE request_id = ? AND to_status = 'APPROVED'",
                         (req.id,)).fetchone()[0]
    assert audit == 1  # REQ-13: one effect, one audit row


def test_ac18_req18_parallel_retries_with_the_same_key_create_one_request(db_path, conn, staff):
    cw = staff["np1-cw"]
    barrier = threading.Barrier(THREADS)
    ids: list[int | str] = [""] * THREADS

    def worker(i: int) -> None:
        c = connect(db_path)
        try:
            barrier.wait()
            ids[i] = service.create_request(c, cw, "np1-p1", "np1-fund-rent", "rent", "Rent for March", "300.00",
                                            idempotency_key="retry-me").id
        except AppError as err:
            ids[i] = err.code
        finally:
            c.close()

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(THREADS)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert len(set(ids)) == 1 and isinstance(ids[0], int), ids  # every caller got the same request id
    assert conn.execute("SELECT COUNT(*) FROM requests").fetchone()[0] == 1
