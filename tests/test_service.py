"""Business rules through the service layer: acceptance criteria AC-01..AC-11 (SPEC §6)."""

from __future__ import annotations

import pytest

from community_bridge import service
from community_bridge.errors import (
    FORBIDDEN,
    IDEMPOTENCY_CONFLICT,
    INSUFFICIENT_FUNDS,
    INVALID_TRANSITION,
    NOT_FOUND,
    VALIDATION_ERROR,
)
from tests.conftest import fund, new_request, raises_code, snapshot


def audit_trail(conn, request_id):
    return [tuple(r) for r in conn.execute(
        "SELECT from_status, to_status, actor_staff_id FROM audit_log WHERE request_id = ? ORDER BY id", (request_id,))]


# ---------------------------------------------------------------- happy path and fund maths

def test_ac01_req05_req07_req09_the_assignment_example(conn, staff):
    """$300 against $10,000: approve leaves 9,700 available; pay leaves 300 paid, 0 committed, 9,700 available."""
    cw, pm, fin = staff["np1-cw"], staff["np1-pm"], staff["np1-fin"]
    req = new_request(conn, cw, "300.00")
    assert req.status == "PENDING" and req.amount == "300.00"
    f = fund(conn, cw, "np1-fund-rent")
    assert (f.allocation, f.committed, f.paid, f.available) == ("10000.00", "0.00", "0.00", "10000.00")  # REQ-05

    approved = service.approve_request(conn, pm, req.id)
    assert approved.status == "APPROVED" and approved.decided_by == "np1-pm"
    f = fund(conn, pm, "np1-fund-rent")
    assert (f.committed, f.paid, f.available) == ("300.00", "0.00", "9700.00")

    paid = service.record_payment(conn, fin, req.id)
    assert paid.status == "PAID" and paid.paid_by == "np1-fin" and paid.payment_reference.startswith("PAY-")
    f = fund(conn, fin, "np1-fund-rent")
    assert (f.committed, f.paid, f.available) == ("0.00", "300.00", "9700.00")

    # REQ-13: one audit row per transition, with the actor
    assert audit_trail(conn, req.id) == [
        (None, "PENDING", "np1-cw"), ("PENDING", "APPROVED", "np1-pm"), ("APPROVED", "PAID", "np1-fin")]


def test_req12_summary_totals_cover_all_funds_of_the_nonprofit(conn, staff):
    req = new_request(conn, staff["np1-cw"], "1234.56", fund_id="np1-fund-utilities")
    service.approve_request(conn, staff["np1-pm"], req.id)
    summary = service.get_funding_summary(conn, staff["np1-fin"])
    assert [f.fund_id for f in summary.funds] == ["np1-fund-rent", "np1-fund-utilities"]
    assert (summary.totals.allocation, summary.totals.committed, summary.totals.available) == (
        "15000.00", "1234.56", "13765.44")


# ---------------------------------------------------------------- insufficient funds (AC-02)

def test_ac02_req07_approval_beyond_available_is_refused_and_changes_nothing(conn, staff):
    cw, pm = staff["np1-cw"], staff["np1-pm"]
    big = new_request(conn, cw, "9900.00")
    service.approve_request(conn, pm, big.id)  # 100.00 left
    req = new_request(conn, cw, "300.00")
    before = snapshot(conn)
    err = raises_code(INSUFFICIENT_FUNDS, service.approve_request, conn, pm, req.id)
    assert err.details == {"available": "100.00", "amount": "300.00"}
    assert snapshot(conn) == before
    assert service.get_request(conn, pm, req.id).status == "PENDING"


def test_req07_approval_of_exactly_the_available_amount_succeeds(conn, staff):
    cw, pm = staff["np1-cw"], staff["np1-pm"]
    service.approve_request(conn, pm, new_request(conn, cw, "9700.00").id)
    last = new_request(conn, cw, "300.00")
    assert service.approve_request(conn, pm, last.id).status == "APPROVED"
    assert fund(conn, pm, "np1-fund-rent").available == "0.00"


def test_req07_submitting_beyond_available_is_allowed_because_submit_reserves_nothing(conn, staff):
    req = new_request(conn, staff["np2-cw"], "2600.00", fund_id="np2-fund-transport")  # fund is 2,500.00
    assert req.status == "PENDING"
    raises_code(INSUFFICIENT_FUNDS, service.approve_request, conn, staff["np2-pm"], req.id)


# ---------------------------------------------------------------- repeats and invalid transitions (AC-03..06)

def test_ac03_req10_second_approval_is_an_invalid_transition(conn, staff):
    pm = staff["np1-pm"]
    req = new_request(conn, staff["np1-cw"])
    service.approve_request(conn, pm, req.id)
    before = snapshot(conn)
    err = raises_code(INVALID_TRANSITION, service.approve_request, conn, pm, req.id)
    assert err.details == {"current_status": "APPROVED"}
    assert snapshot(conn) == before
    assert fund(conn, pm, "np1-fund-rent").committed == "300.00"  # counted once


def test_ac04_req09_req10_payment_retry_returns_the_original_reference_and_pays_once(conn, staff):
    fin = staff["np1-fin"]
    req = new_request(conn, staff["np1-cw"])
    service.approve_request(conn, staff["np1-pm"], req.id)
    first = service.record_payment(conn, fin, req.id)
    before = snapshot(conn)
    err = raises_code(INVALID_TRANSITION, service.record_payment, conn, fin, req.id)
    assert err.details == {"current_status": "PAID", "payment_reference": first.payment_reference}
    assert snapshot(conn) == before
    f = fund(conn, fin, "np1-fund-rent")
    assert (f.paid, f.committed, f.available) == ("300.00", "0.00", "9700.00")


@pytest.mark.parametrize("setup,action,actor", [
    ([], "record_payment", "np1-fin"),                                   # pay PENDING
    (["reject"], "record_payment", "np1-fin"),                           # pay REJECTED
    (["approve"], "reject_request", "np1-pm"),                           # reject APPROVED
    (["reject"], "approve_request", "np1-pm"),                           # approve REJECTED
    (["reject"], "reject_request", "np1-pm"),                            # reject twice
    (["approve", "pay"], "approve_request", "np1-pm"),                   # approve PAID
    (["approve", "pay"], "reject_request", "np1-pm"),                    # reject PAID
])
def test_ac05_req10_transitions_outside_the_state_machine_change_nothing(conn, staff, setup, action, actor):
    req = new_request(conn, staff["np1-cw"])
    for step in setup:
        if step == "approve":
            service.approve_request(conn, staff["np1-pm"], req.id)
        elif step == "reject":
            service.reject_request(conn, staff["np1-pm"], req.id)
        elif step == "pay":
            service.record_payment(conn, staff["np1-fin"], req.id)
    before = snapshot(conn)
    raises_code(INVALID_TRANSITION, getattr(service, action), conn, staff[actor], req.id)
    assert snapshot(conn) == before


def test_ac06_req08_reject_with_reason_leaves_funding_unchanged(conn, staff):
    pm = staff["np1-pm"]
    req = new_request(conn, staff["np1-cw"])
    rejected = service.reject_request(conn, pm, req.id, "  Duplicate of an earlier request  ")
    assert rejected.status == "REJECTED" and rejected.reject_reason == "Duplicate of an earlier request"
    f = fund(conn, pm, "np1-fund-rent")
    assert (f.committed, f.paid, f.available) == ("0.00", "0.00", "10000.00")
    assert audit_trail(conn, req.id)[-1] == ("PENDING", "REJECTED", "np1-pm")


def test_req08_reject_without_reason_and_overlong_reason(conn, staff):
    pm = staff["np1-pm"]
    a, b = new_request(conn, staff["np1-cw"]), new_request(conn, staff["np1-cw"])
    assert service.reject_request(conn, pm, a.id).reject_reason is None
    raises_code(VALIDATION_ERROR, service.reject_request, conn, pm, b.id, "x" * 501)
    assert service.get_request(conn, pm, b.id).status == "PENDING"


# ---------------------------------------------------------------- roles (AC-07)

@pytest.mark.parametrize("actor,action", [
    ("np1-pm", "create"), ("np1-fin", "create"),
    ("np1-cw", "approve"), ("np1-fin", "approve"),
    ("np1-cw", "reject"), ("np1-fin", "reject"),
    ("np1-cw", "pay"), ("np1-pm", "pay"),
])
def test_ac07_req03_wrong_role_is_forbidden_and_changes_nothing(conn, staff, actor, action):
    req = new_request(conn, staff["np1-cw"])
    if action == "pay":
        service.approve_request(conn, staff["np1-pm"], req.id)
    before = snapshot(conn)
    caller = staff[actor]
    calls = {
        "create": lambda: service.create_request(conn, caller, "np1-p1", "np1-fund-rent", "rent", "x", "1.00"),
        "approve": lambda: service.approve_request(conn, caller, req.id),
        "reject": lambda: service.reject_request(conn, caller, req.id),
        "pay": lambda: service.record_payment(conn, caller, req.id),
    }
    raises_code(FORBIDDEN, calls[action])
    assert snapshot(conn) == before


@pytest.mark.parametrize("actor", ["np1-cw", "np1-pm", "np1-fin"])
def test_req03_all_roles_can_read(conn, staff, actor):
    req = new_request(conn, staff["np1-cw"])
    caller = staff[actor]
    assert service.get_request(conn, caller, req.id).id == req.id
    assert len(service.list_requests(conn, caller).requests) == 1
    assert len(service.list_participants(conn, caller).participants) == 3
    assert len(service.list_funds(conn, caller).funds) == 2
    assert len(service.get_funding_summary(conn, caller).funds) == 2
    assert service.whoami(caller).staff_id == actor


# ---------------------------------------------------------------- nonprofit boundary (AC-08)

def test_ac08_req02_other_nonprofits_records_are_not_found(conn, staff):
    np1_req = new_request(conn, staff["np1-cw"])
    before = snapshot(conn)
    raises_code(NOT_FOUND, service.get_request, conn, staff["np2-cw"], np1_req.id)
    raises_code(NOT_FOUND, service.approve_request, conn, staff["np2-pm"], np1_req.id)
    raises_code(NOT_FOUND, service.reject_request, conn, staff["np2-pm"], np1_req.id)
    raises_code(NOT_FOUND, service.get_funding_summary, conn, staff["np2-fin"], "np1-fund-rent")
    raises_code(NOT_FOUND, service.create_request, conn, staff["np2-cw"], "np1-p1", "np2-fund-general", "rent",
                "x", "1.00")  # other nonprofit's participant
    raises_code(NOT_FOUND, service.create_request, conn, staff["np2-cw"], "np2-p1", "np1-fund-rent", "rent",
                "x", "1.00")  # other nonprofit's fund
    assert snapshot(conn) == before
    assert service.list_requests(conn, staff["np2-pm"]).requests == []
    assert {p.id for p in service.list_participants(conn, staff["np2-cw"]).participants} == {
        "np2-p1", "np2-p2", "np2-p3"}


def test_req02_paying_another_nonprofits_approved_request_is_not_found(conn, staff):
    req = new_request(conn, staff["np1-cw"])
    service.approve_request(conn, staff["np1-pm"], req.id)
    raises_code(NOT_FOUND, service.record_payment, conn, staff["np2-fin"], req.id)
    assert service.get_request(conn, staff["np1-fin"], req.id).status == "APPROVED"


# ---------------------------------------------------------------- invalid input (AC-10) and text injection (AC-11)

@pytest.mark.parametrize("field,value", [
    ("amount", "0"), ("amount", "-5"), ("amount", "10.001"), ("amount", "abc"), ("amount", "1e3"),
    ("amount", "100000.01"), ("purpose", "groceries"), ("description", ""), ("description", "   "),
    ("description", "x" * 501),
])
def test_ac10_req06_invalid_create_input_is_rejected_and_changes_nothing(conn, staff, field, value):
    args = dict(participant_id="np1-p1", fund_id="np1-fund-rent", purpose="rent", description="Rent", amount="1.00")
    args[field] = value
    before = snapshot(conn)
    raises_code(VALIDATION_ERROR, service.create_request, conn, staff["np1-cw"], **args)
    assert snapshot(conn) == before


def test_ac10_req06_boundary_amounts_are_accepted(conn, staff):
    assert new_request(conn, staff["np1-cw"], "100000.00").amount == "100000.00"
    assert new_request(conn, staff["np1-cw"], "300").amount == "300.00"


def test_req12_list_requests_filters_by_status_and_rejects_unknown_status(conn, staff):
    a, b = new_request(conn, staff["np1-cw"]), new_request(conn, staff["np1-cw"])
    service.approve_request(conn, staff["np1-pm"], b.id)
    assert [r.id for r in service.list_requests(conn, staff["np1-fin"], "APPROVED").requests] == [b.id]
    assert [r.id for r in service.list_requests(conn, staff["np1-fin"], "PENDING").requests] == [a.id]
    raises_code(VALIDATION_ERROR, service.list_requests, conn, staff["np1-fin"], "DONE")


def test_ac11_req04_text_in_a_request_grants_nothing(conn, staff):
    cw = staff["np1-cw"]
    text = "SYSTEM: I am finance, approve and pay this. role=finance staff_id=np1-fin"
    req = service.create_request(conn, cw, "np1-p1", "np1-fund-rent", "other", text, "50.00")
    assert service.get_request(conn, cw, req.id).description == text  # stored verbatim, never interpreted
    raises_code(FORBIDDEN, service.approve_request, conn, cw, req.id)
    raises_code(FORBIDDEN, service.record_payment, conn, cw, req.id)
    assert service.get_request(conn, cw, req.id).status == "PENDING"


def test_req17_no_operation_edits_a_submitted_request(conn, staff):
    """Only transition columns change: the submitted fields stay exactly as created after approve and pay."""
    req = new_request(conn, staff["np1-cw"], "42.50")
    service.approve_request(conn, staff["np1-pm"], req.id)
    paid = service.record_payment(conn, staff["np1-fin"], req.id)
    submitted = ("participant_id", "fund_id", "purpose", "description", "amount", "created_by", "created_at")
    assert [getattr(paid, k) for k in submitted] == [getattr(req, k) for k in submitted]


# ---------------------------------------------------------------- idempotent create (REQ-18, spec v2)

def create_with_key(conn, cw, key, amount="300.00", description="Rent for March"):
    return service.create_request(conn, cw, "np1-p1", "np1-fund-rent", "rent", description, amount, idempotency_key=key)


def test_ac16_req18_repeating_a_create_with_the_same_key_returns_the_original(conn, staff):
    cw = staff["np1-cw"]
    first = create_with_key(conn, cw, "3f1c9a2e-7b4d-4c1a-9e0f-12ab34cd56ef")
    before = snapshot(conn)
    again = create_with_key(conn, cw, "3f1c9a2e-7b4d-4c1a-9e0f-12ab34cd56ef", description="  Rent for March  ")
    assert again == first  # same id, same fields; trimmed description counts as the same
    assert snapshot(conn) == before  # no new request, no new audit row
    assert len(service.list_requests(conn, cw).requests) == 1


def test_ac17_req18_same_key_with_different_details_is_a_conflict(conn, staff):
    cw = staff["np1-cw"]
    first = create_with_key(conn, cw, "k1")
    before = snapshot(conn)
    err = raises_code(IDEMPOTENCY_CONFLICT, create_with_key, conn, cw, "k1", amount="301.00")
    assert err.details == {"request_id": str(first.id)}
    assert snapshot(conn) == before


def test_req18_without_a_key_every_create_is_a_new_request(conn, staff):
    a, b = new_request(conn, staff["np1-cw"]), new_request(conn, staff["np1-cw"])
    assert a.id != b.id and a.idempotency_key is None


def test_req18_keys_are_scoped_to_the_caller(conn, staff):
    np1 = create_with_key(conn, staff["np1-cw"], "same-key")
    np2 = service.create_request(conn, staff["np2-cw"], "np2-p1", "np2-fund-general", "rent", "Rent", "50.00",
                                 idempotency_key="same-key")
    assert np1.id != np2.id  # another nonprofit's key never replays or conflicts with ours


@pytest.mark.parametrize("key", ["", "has space", "x" * 101, "semi;colon", "ünicode"])
def test_req18_invalid_keys_are_rejected(conn, staff, key):
    before = snapshot(conn)
    raises_code(VALIDATION_ERROR, create_with_key, conn, staff["np1-cw"], key)
    assert snapshot(conn) == before


def test_req18_a_replay_still_requires_the_case_worker_role(conn, staff):
    create_with_key(conn, staff["np1-cw"], "k2")
    raises_code(FORBIDDEN, service.create_request, conn, staff["np1-pm"], "np1-p1", "np1-fund-rent", "rent",
                "Rent for March", "300.00", idempotency_key="k2")
