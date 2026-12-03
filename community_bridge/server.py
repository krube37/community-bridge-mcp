"""MCP server over stdio (SPEC §4, §5). A thin layer: one tool = one service call.

    COMMUNITY_BRIDGE_DB=data/community_bridge.db STAFF_ID=np1-cw uv run python -m community_bridge.server

The identity is resolved ONCE, at start, from STAFF_ID (REQ-01). A missing or unknown STAFF_ID does not stop the server:
every tool then answers UNAUTHENTICATED, so the client gets a structured reason. Business errors become MCP tool errors
(is_error=true) whose text is JSON {"code", "message", "details"?} (REQ-14). Logs go to stderr only; stdout is the MCP
protocol channel (REQ-15).

Why errors are returned, not raised: the SDK prefixes a raised ToolError's text with "Error executing tool <name>: ", so the
text would no longer be JSON. A tool may instead return its own CallToolResult(is_error=True); the SDK passes it through
unchanged and skips output-schema validation for error results (mcp 2.3.0, func_metadata.convert_result).
"""

from __future__ import annotations

import logging
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Literal, TypeVar

from mcp.server.mcpserver import MCPServer
from mcp_types import CallToolResult, TextContent
from pydantic import Field

from community_bridge import service
from community_bridge.db import connect, db_path_from_env
from community_bridge.errors import UNAUTHENTICATED, AppError
from community_bridge.identity import Caller, resolve_caller
from community_bridge.models import (
    FundingSummary,
    FundList,
    ParticipantList,
    Request,
    RequestList,
    WhoAmI,
)

log = logging.getLogger("community_bridge.server")
T = TypeVar("T")

RequestId = Annotated[int, Field(description="The request's numeric id")]


def error_result(err: AppError) -> CallToolResult:
    """An MCP tool error whose text is exactly the JSON {"code", "message", "details"?} (REQ-14)."""
    return CallToolResult(content=[TextContent(type="text", text=err.to_json())], is_error=True)


def build_server(db_path: str | Path, staff_id: str | None) -> MCPServer:
    """Create the MCP server for one caller identity. The database must already exist (run the reset command)."""
    db_path = Path(db_path)
    if not db_path.exists():
        raise FileNotFoundError(f"database {db_path} not found; run: uv run python -m community_bridge.seed")
    conn = connect(db_path)
    try:
        caller = resolve_caller(conn, staff_id)
    finally:
        conn.close()
    if caller is None:
        log.warning("STAFF_ID is missing or unknown: every tool will answer UNAUTHENTICATED")
    else:
        log.info("serving as %s (%s, %s)", caller.staff_id, caller.role, caller.nonprofit_id)

    def call(operation: Callable[..., T], *args: object) -> T | CallToolResult:
        """Check identity, run one service operation on a fresh connection, map AppError to a structured tool error."""
        if caller is None:
            return error_result(AppError(UNAUTHENTICATED, "STAFF_ID is missing or not a known staff member"))
        c = connect(db_path)
        try:
            return operation(c, caller, *args)
        except AppError as err:
            log.info("refused %s for %s: %s", operation.__name__, caller.staff_id, err.code)
            return error_result(err)
        finally:
            c.close()

    mcp = MCPServer(
        name="community-bridge",
        instructions=(
            "Emergency assistance funding for one nonprofit. The caller's identity, role and nonprofit are fixed by the "
            "server. Amounts are USD strings like \"300.00\". Errors are JSON {code, message, details}."
        ),
    )

    @mcp.tool()
    def whoami() -> WhoAmI:
        """Who the server is acting as: staff id, name, role and nonprofit. Read-only."""
        return call(lambda _c, who: service.whoami(who))

    @mcp.tool()
    def list_participants() -> ParticipantList:
        """List the participants of your nonprofit (id and name). Read-only; all roles."""
        return call(service.list_participants)

    @mcp.tool()
    def list_funds() -> FundList:
        """List your nonprofit's funds with their fixed allocation. Read-only; all roles."""
        return call(service.list_funds)

    @mcp.tool()
    def create_request(
        participant_id: Annotated[str, Field(description="A participant id from list_participants")],
        fund_id: Annotated[str, Field(description="A fund id from list_funds")],
        purpose: Annotated[Literal["rent", "utilities", "transportation", "other"], Field(description="What it is for")],
        description: Annotated[str, Field(description="Short description, 1-500 characters")],
        amount: Annotated[str, Field(description='USD amount as a string, e.g. "300.00"; > 0, max "100000.00"')],
        idempotency_key: Annotated[
            str | None,
            Field(description="Optional key (1-100 of A-Z a-z 0-9 - _ . :, e.g. a UUID). Retrying with the same key and "
                              "details returns the original request instead of creating a duplicate."),
        ] = None,
    ) -> Request:
        """Submit an assistance request (status PENDING). Reserves no money. Case workers only. Pass an
        idempotency_key to make retries safe."""
        return call(service.create_request, participant_id, fund_id, purpose, description, amount, idempotency_key)

    @mcp.tool()
    def approve_request(request_id: RequestId) -> Request:
        """Approve a PENDING request: reserves its full amount against its fund if enough is available (else
        INSUFFICIENT_FUNDS and it stays PENDING). Program managers only."""
        return call(service.approve_request, request_id)

    @mcp.tool()
    def reject_request(
        request_id: RequestId,
        reason: Annotated[str | None, Field(description="Optional reason, at most 500 characters")] = None,
    ) -> Request:
        """Reject a PENDING request. Funding is unchanged. Program managers only."""
        return call(service.reject_request, request_id, reason)

    @mcp.tool()
    def record_payment(request_id: RequestId) -> Request:
        """Record the simulated payment of an APPROVED request (full amount, once): committed money becomes paid and a
        payment reference is returned. A repeat answers INVALID_TRANSITION with the original reference. Finance only."""
        return call(service.record_payment, request_id)

    @mcp.tool()
    def get_request(request_id: RequestId) -> Request:
        """Get one request of your nonprofit. Read-only; all roles."""
        return call(service.get_request, request_id)

    @mcp.tool()
    def list_requests(
        status: Annotated[
            Literal["PENDING", "APPROVED", "REJECTED", "PAID"] | None, Field(description="Optional status filter")
        ] = None,
    ) -> RequestList:
        """List your nonprofit's requests in id order (at most 200), optionally by status. Read-only; all roles."""
        return call(service.list_requests, status)

    @mcp.tool()
    def get_funding_summary(
        fund_id: Annotated[str | None, Field(description="Optional fund id; all funds when omitted")] = None,
    ) -> FundingSummary:
        """Allocation, committed (approved, unpaid), paid and available (allocation - committed - paid) per fund, plus
        totals, in USD. Read-only; all roles."""
        return call(service.get_funding_summary, fund_id)

    return mcp


def main() -> int:
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        server = build_server(db_path_from_env(), os.environ.get("STAFF_ID"))
    except FileNotFoundError as err:
        log.error("%s", err)
        return 1
    server.run("stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
