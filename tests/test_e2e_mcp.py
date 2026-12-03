"""End to end through MCP over stdio (AC-14, AC-15): real server processes started the way an MCP client starts them,
one process per fixture identity, sharing one database file."""

from __future__ import annotations

import json
import queue
import subprocess
import sys
import threading
from pathlib import Path

import anyio
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from mcp_types.version import LATEST_HANDSHAKE_VERSION

REPO = Path(__file__).resolve().parent.parent


def server_params(db_path, staff_id: str | None) -> StdioServerParameters:
    env = {"COMMUNITY_BRIDGE_DB": str(db_path)}
    if staff_id is not None:
        env["STAFF_ID"] = staff_id
    return StdioServerParameters(command=sys.executable, args=["-m", "community_bridge.server"], env=env, cwd=REPO)


async def call(db_path, staff_id, tool, args=None):
    async with Client(server_params(db_path, staff_id)) as client:
        return await client.call_tool(tool, args or {})


def test_ac14_full_workflow_through_mcp_stdio(db_path):
    async def go():
        async with Client(server_params(db_path, "np1-cw")) as cw:
            tools = {t.name for t in (await cw.list_tools()).tools}
            me = (await cw.call_tool("whoami", {})).structured_content
            created = await cw.call_tool("create_request", {
                "participant_id": "np1-p1", "fund_id": "np1-fund-rent", "purpose": "rent",
                "description": "Rent for March", "amount": "300.00"})
        request_id = created.structured_content["id"]
        approved = await call(db_path, "np1-pm", "approve_request", {"request_id": request_id})
        after_approve = await call(db_path, "np1-pm", "get_funding_summary", {"fund_id": "np1-fund-rent"})
        paid = await call(db_path, "np1-fin", "record_payment", {"request_id": request_id})
        summary = await call(db_path, "np1-fin", "get_funding_summary", {"fund_id": "np1-fund-rent"})
        other_nonprofit = await call(db_path, "np2-pm", "get_request", {"request_id": request_id})
        no_identity = await call(db_path, None, "list_requests")
        return tools, me, created, approved, after_approve, paid, summary, other_nonprofit, no_identity

    tools, me, created, approved, after_approve, paid, summary, other_nonprofit, no_identity = anyio.run(go)
    assert len(tools) == 10
    assert (me["staff_id"], me["role"], me["nonprofit_id"]) == ("np1-cw", "case_worker", "np1")
    assert created.structured_content["status"] == "PENDING"
    assert approved.structured_content["status"] == "APPROVED"
    f = after_approve.structured_content["funds"][0]
    assert (f["committed"], f["available"]) == ("300.00", "9700.00")
    assert paid.structured_content["status"] == "PAID"
    assert paid.structured_content["payment_reference"].startswith("PAY-")
    f = summary.structured_content["funds"][0]
    assert (f["allocation"], f["committed"], f["paid"], f["available"]) == ("10000.00", "0.00", "300.00", "9700.00")
    assert json.loads(other_nonprofit.content[0].text)["code"] == "NOT_FOUND"
    assert json.loads(no_identity.content[0].text)["code"] == "UNAUTHENTICATED"


def test_ac15_req15_stdout_carries_only_mcp_messages_and_logs_go_to_stderr(db_path):
    """Speak raw JSON-RPC to the server: every stdout line must be a JSON-RPC message; the log line is on stderr."""
    messages = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": LATEST_HANDSHAKE_VERSION, "capabilities": {},
            "clientInfo": {"name": "stdout-check", "version": "1"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "whoami", "arguments": {}}},
    ]
    proc = subprocess.Popen(
        [sys.executable, "-m", "community_bridge.server"], cwd=REPO,
        env={"COMMUNITY_BRIDGE_DB": str(db_path), "STAFF_ID": "np1-cw", "PATH": "/usr/bin:/bin"},
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    lines: queue.Queue[str] = queue.Queue()
    reader = threading.Thread(target=lambda: [lines.put(line) for line in proc.stdout], daemon=True)
    reader.start()
    try:
        for message in messages:
            proc.stdin.write(json.dumps(message) + "\n")
        proc.stdin.flush()
        out: list[str] = []
        while not any('"id":2' in line.replace(" ", "") for line in out):  # keep stdin open until the reply arrives
            out.append(lines.get(timeout=30))
        proc.stdin.close()  # end of input: the server shuts down
        err = proc.stderr.read()
        proc.wait(timeout=30)
        reader.join(timeout=10)  # everything written to stdout until exit, including anything flushed at exit
        while not lines.empty():
            out.append(lines.get())
    finally:
        proc.kill()
    parsed = [json.loads(line) for line in out if line.strip()]  # fails if anything else was printed to stdout
    assert all(msg.get("jsonrpc") == "2.0" for msg in parsed)
    whoami = next(m for m in parsed if m.get("id") == 2)
    assert whoami["result"]["structuredContent"]["staff_id"] == "np1-cw"
    assert "serving as np1-cw" in err
