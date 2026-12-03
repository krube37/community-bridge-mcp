"""Reproducible MCP client demo (no language model involved).

    uv run python scripts/demo_client.py

Resets a separate demo database, then starts the MCP server over stdio once per fixture identity, exactly as an MCP client
would: the case worker discovers the tools and creates a request, the program manager approves it, finance records the
payment and reads the final funding summary.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import anyio
from mcp import Client
from mcp.client.stdio import StdioServerParameters

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from community_bridge.seed import reset_database  # noqa: E402

DEMO_DB = REPO / "data" / "demo.db"


def server(staff_id: str) -> StdioServerParameters:
    return StdioServerParameters(command=sys.executable, args=["-m", "community_bridge.server"], cwd=REPO,
                                 env={"COMMUNITY_BRIDGE_DB": str(DEMO_DB), "STAFF_ID": staff_id})


def show(title: str, result) -> dict:
    data = json.loads(result.content[0].text) if result.is_error else result.structured_content
    print(f"\n== {title}{'  (ERROR)' if result.is_error else ''}\n{json.dumps(data, indent=2)}")
    return data


async def main() -> None:
    reset_database(DEMO_DB)
    print(f"Demo database reset: {DEMO_DB.relative_to(REPO)}")

    async with Client(server("np1-cw")) as cw:
        tools = (await cw.list_tools()).tools
        print("\n== Discovered tools\n" + "\n".join(f"- {t.name}: {' '.join(t.description.split())}" for t in tools))
        show("whoami (case worker)", await cw.call_tool("whoami"))
        show("list_participants", await cw.call_tool("list_participants"))
        show("list_funds", await cw.call_tool("list_funds"))
        request = show("create_request (case worker)", await cw.call_tool("create_request", {
            "participant_id": "np1-p1", "fund_id": "np1-fund-rent", "purpose": "rent",
            "description": "March rent shortfall", "amount": "300.00"}))

    async with Client(server("np1-pm")) as pm:
        show("approve_request (program manager)", await pm.call_tool("approve_request", {"request_id": request["id"]}))
        show("funding summary after approval", await pm.call_tool("get_funding_summary", {"fund_id": "np1-fund-rent"}))

    async with Client(server("np1-fin")) as fin:
        show("record_payment (finance)", await fin.call_tool("record_payment", {"request_id": request["id"]}))
        show("record_payment again (retry: no second effect)",
             await fin.call_tool("record_payment", {"request_id": request["id"]}))
        show("final funding summary", await fin.call_tool("get_funding_summary"))


if __name__ == "__main__":
    anyio.run(main)
