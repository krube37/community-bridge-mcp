"""Tool output models (SPEC §4). The MCP SDK turns these into each tool's output schema. Money is always a "0.00" string."""

from __future__ import annotations

from pydantic import BaseModel


class WhoAmI(BaseModel):
    staff_id: str
    name: str
    role: str
    nonprofit_id: str
    nonprofit_name: str


class Participant(BaseModel):
    id: str
    name: str


class ParticipantList(BaseModel):
    participants: list[Participant]


class Fund(BaseModel):
    id: str
    name: str
    allocation: str


class FundList(BaseModel):
    funds: list[Fund]


class Request(BaseModel):
    id: int
    participant_id: str
    fund_id: str
    purpose: str
    description: str
    amount: str
    status: str
    created_by: str
    created_at: str
    decided_by: str | None = None
    decided_at: str | None = None
    reject_reason: str | None = None
    paid_by: str | None = None
    paid_at: str | None = None
    payment_reference: str | None = None
    idempotency_key: str | None = None


class RequestList(BaseModel):
    requests: list[Request]


class FundBalance(BaseModel):
    fund_id: str
    name: str
    allocation: str
    committed: str
    paid: str
    available: str


class Totals(BaseModel):
    allocation: str
    committed: str
    paid: str
    available: str


class FundingSummary(BaseModel):
    funds: list[FundBalance]
    totals: Totals
