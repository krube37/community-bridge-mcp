"""The MCP tool layer, in process (the SDK's in-memory client): discovery, schemas, structured errors, identity (AC-09)."""

from __future__ import annotations

import json

import anyio
import pytest
from mcp import Client

from community_bridge.errors import ErrorBody
from community_bridge.schema_export import OUTPUT, current_schemas, render
from community_bridge.server import build_server

EXPECTED_TOOLS = {
    "whoami", "list_participants", "list_funds", "create_request", "approve_request", "reject_request",
    "record_payment", "get_request", "list_requests", "get_funding_summary",
}
CREATE_ARGS = {"participant_id": "np1-p1", "fund_id": "np1-fund-rent", "purpose": "rent",
               "description": "Rent for March", "amount": "300.00"}


def run(coro_fn):
    return anyio.run(coro_fn)


def error_of(result) -> dict:
    assert result.is_error, "expected a tool error"
    body = json.loads(result.content[0].text)  # the whole text is JSON (REQ-14)
    ErrorBody.model_validate(body)  # and it matches the documented error schema
    return body


def test_req12_tools_are_discoverable_with_output_schemas(db_path):
    async def go():
        async with Client(build_server(db_path, "np1-cw")) as c:
            return (await c.list_tools()).tools
    tools = run(go)
    assert {t.name for t in tools} == EXPECTED_TOOLS
    assert all(t.description and t.output_schema for t in tools)


def test_req04_no_tool_accepts_an_identity_role_or_nonprofit_argument(db_path):
    async def go():
        async with Client(build_server(db_path, "np1-cw")) as c:
            return (await c.list_tools()).tools
    for tool in run(go):
        params = set((tool.input_schema or {}).get("properties", {}))
        assert not params & {"staff_id", "role", "nonprofit_id", "actor", "caller"}, tool.name


def test_req14_business_errors_are_json_tool_errors(db_path):
    async def go():
        async with Client(build_server(db_path, "np1-cw")) as c:
            created = await c.call_tool("create_request", CREATE_ARGS)
            forbidden = await c.call_tool("approve_request", {"request_id": created.structured_content["id"]})
            missing = await c.call_tool("get_request", {"request_id": 999})
            bad = await c.call_tool("create_request", {**CREATE_ARGS, "amount": "10.001"})
            return created, forbidden, missing, bad
    created, forbidden, missing, bad = run(go)
    assert not created.is_error and created.structured_content["status"] == "PENDING"
    assert error_of(forbidden)["code"] == "FORBIDDEN"
    assert error_of(missing)["code"] == "NOT_FOUND"
    assert error_of(bad)["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize("staff_id", [None, "nobody"])
def test_ac09_req01_missing_or_unknown_identity_is_refused_by_every_tool(db_path, staff_id):
    calls = [("whoami", {}), ("list_participants", {}), ("list_funds", {}), ("create_request", CREATE_ARGS),
             ("approve_request", {"request_id": 1}), ("reject_request", {"request_id": 1}),
             ("record_payment", {"request_id": 1}), ("get_request", {"request_id": 1}), ("list_requests", {}),
             ("get_funding_summary", {})]

    async def go():
        async with Client(build_server(db_path, staff_id)) as c:
            return [await c.call_tool(name, args) for name, args in calls]
    for (name, _), result in zip(calls, run(go)):
        assert error_of(result)["code"] == "UNAUTHENTICATED", name


def test_req05_schema_rejects_wrong_types_before_our_code_runs(db_path):
    """A JSON number for amount or an unknown purpose never reaches the service (SDK input-schema check)."""
    async def go():
        async with Client(build_server(db_path, "np1-cw")) as c:
            a = await c.call_tool("create_request", {**CREATE_ARGS, "amount": 300})
            b = await c.call_tool("create_request", {**CREATE_ARGS, "purpose": "groceries"})
            listed = await c.call_tool("list_requests", {})
            return a, b, listed
    a, b, listed = run(go)
    assert a.is_error and b.is_error
    assert listed.structured_content["requests"] == []


def test_req12_committed_schema_file_matches_the_server():
    """docs/tool_schemas.json is generated from the code; if a tool's schema changes, regenerate it
    (uv run python -m community_bridge.schema_export) so the documented interface never drifts."""
    assert OUTPUT.read_text(encoding="utf-8") == render(run(current_schemas))


def test_ac16_req18_retry_through_mcp_returns_the_same_request(db_path):
    async def go():
        async with Client(build_server(db_path, "np1-cw")) as c:
            first = await c.call_tool("create_request", {**CREATE_ARGS, "idempotency_key": "mcp-retry-1"})
            again = await c.call_tool("create_request", {**CREATE_ARGS, "idempotency_key": "mcp-retry-1"})
            conflict = await c.call_tool("create_request", {**CREATE_ARGS, "amount": "1.00",
                                                            "idempotency_key": "mcp-retry-1"})
            listed = await c.call_tool("list_requests", {})
            return first, again, conflict, listed
    first, again, conflict, listed = run(go)
    assert first.structured_content == again.structured_content
    assert error_of(conflict)["code"] == "IDEMPOTENCY_CONFLICT"
    assert len(listed.structured_content["requests"]) == 1
