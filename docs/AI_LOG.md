# AI workflow evidence

I (Hemanth) directed a Claude Code agent remotely and approved each checkpoint before work continued: CP1 questions, CP2
spec, CP3 core, CP4 final, then push. The agent wrote drafts, code and tests; I set scope, answered the open questions,
reviewed the spec and the real test output, and approved commits and the push. Three examples, as they happened:

## 1. Requirements and specification
- **Prompt (excerpt):** "Ask the questions and I'll answer and also tell me your recommended too."
- **Result:** the agent asked eight multiple-choice questions, each with a recommended option: identity timing, insufficient
  funds, amount cap, error format, IDs, tool set, text limits, and downloads/git author. I accepted seven and changed one: the
  per-request cap from the suggested $1,000,000.00 to $100,000.00.
- **Evidence:** SPEC v1 (REQ-06, §2, open question 5), committed before any code; `test_ac10_req06_*` checks the cap.

## 2. Implementation planning and coding
- **Context:** my rules said "official MCP Python SDK (FastMCP)". Before writing the spec, the agent installed the SDK and
  imported it. `mcp.server.fastmcp` failed with the SDK's own message: version 2.x renamed it `MCPServer`. The agent asked,
  recommending 1.30.0 (FastMCP) for lower risk; I chose 2.3.0.
- **Correction:** the first error path raised the SDK's `ToolError(json)`. An in-memory smoke test showed the text came back
  as `Error executing tool approve_request: {"code": ...}`, which broke the spec's "text is exactly JSON" rule. The agent
  read the SDK source (`Tool.run`, `convert_result`) and switched to returning `CallToolResult(is_error=True)`, which the SDK
  passes through unchanged (SPEC Revisions v1.1).
- **Evidence:** the ImportError text; `uv.lock` pins mcp 2.3.0; `test_req14_business_errors_are_json_tool_errors` parses the
  whole error text with `json.loads`.

## 3. Debugging and verification
- **Prompt (my rule):** "Never claim a test passed without running it."
- **What was done:** the agent broke each protection on purpose, ran the tests, and restored the code with `git checkout`;
  nothing broken was committed.
  - Funds check disabled: exactly the 2 funds tests failed.
  - Funds check moved outside the lock: 5 of 10 parallel approvals succeeded (`assert 5 == 1`), an overspend, so the
    concurrency test failed.
  - `BEGIN` instead of `BEGIN IMMEDIATE`: 9 approvals crashed with "database is locked", and the test failed.
- **Correction:** a stray `print` in the server did **not** fail the agent's first stdout test (AC-15). That test read stdout
  only until the expected reply, and Python flushed the buffered print at exit, after that. The agent changed the test to read
  stdout to the end. It then failed with `JSONDecodeError` on the stray line, and passed once the print was removed.
- **Evidence:** the pytest output of each run; the suite at submission passed (84, then 97 after the v2 change), also from a fresh clone
  (`uv sync --frozen`).
- **A slip in the agent's own process (v2 change):** after the deliberate-bug run for the parallel retry test (AC-18 failed
  as expected), restoring with `git checkout` also discarded the not-yet-committed schema change (the `idempotency_key`
  column). The agent noticed from `git diff`, re-applied it, and re-ran the suite (97 passed). Rule adopted: commit before
  breaking code on purpose.
