# AI workflow log

How this was built: I (Hemanth) directed a Claude Code agent (Anthropic) remotely from my phone and reviewed and approved
each checkpoint (CP1 questions, CP2 specification, CP3 core, CP4 final) before work continued. The agent wrote drafts, code
and tests; I decided scope and assumptions, reviewed the spec and the test evidence, and approved pushes.

Entries are recorded as they happen: the prompt or context, what the AI produced, what was corrected (if anything), and the
independent evidence used to check it. No mistakes are invented.

## Entries

### 1. Setup (3 Dec 2026)
- Prompt (excerpt): "Create a PRIVATE GitHub repo ... under my PERSONAL GitHub account — NOT any organisation ... If you're
  unsure which account the credentials belong to, ask me before creating anything."
- What the agent did: checked `gh api user` (account type `User`, not an organisation) and the account's organisations before
  creating anything, and created the repo explicitly under that user's namespace.
- Evidence: `gh api user` output (type User) and `gh repo view` showing a private repo owned by the personal account.

### 2. Requirements: assumptions proposed by the agent, one changed by me (CP1, 3 Dec)
- Prompt (excerpt): "CP1: ambiguity questions + your proposed assumptions ... Ask the questions and I'll answer and also tell
  me your recommended too."
- Result: the agent asked 8 multiple-choice questions with a recommended option each (identity timing, insufficient funds,
  amount cap, error format, IDs, tool set, text limits, downloads/git author). I accepted 7 recommendations and changed one:
  the per-request cap, from the suggested $1,000,000.00 to $100,000.00.
- Evidence: my answers are recorded in SPEC.md v1 (REQ-06, §2, open question 5).

### 3. Implementation planning: the SDK named in my brief had been renamed (CP1, 3 Dec)
- Context: my rules said "official MCP Python SDK (FastMCP)". The agent installed the latest `mcp` package (2.3.0) and,
  before writing the spec, imported it to check the API.
- Result: `import mcp.server.fastmcp` failed with the SDK's own message that 2.x renamed FastMCP to `MCPServer`. The agent
  stopped and asked; it recommended pinning 1.30.0 (FastMCP, the API it knows best inside the time cap); I chose 2.3.0
  (`MCPServer`, current major version).
- Evidence: the ImportError text from the installed package; `uv.lock` pins mcp 2.3.0; release dates checked on PyPI
  (2.0.0 on 2026-07-28, 1.30.0 on 2026-09-07, 2.3.0 on 2026-10-02).
- Also caught (not an AI suggestion error, a setup slip): `uv init` created a Python 3.13 environment despite
  `--python 3.12`; the agent noticed from the version print and pinned 3.12 (`.python-version`, `requires-python <3.13`).

### 4. Debugging: tool errors were not pure JSON (CP3, 3 Dec)
- Context: SPEC §4 says a business error is an MCP tool error whose text is JSON `{code, message, details?}`. The agent's
  first version raised the SDK's `ToolError(json)`.
- Found by: an in-memory smoke test before writing the test suite. The error text came back as
  `Error executing tool approve_request: {"code": "FORBIDDEN", ...}`: the SDK adds that prefix to every raised `ToolError`.
- Change: the agent read the SDK source (`mcpserver/tools/base.py` `Tool.run`, `utilities/func_metadata.py`
  `convert_result`), saw that a tool may return its own `CallToolResult(is_error=True)`, which the SDK passes through
  unchanged and does not validate against the output schema, and switched to that (`server.error_result`).
- Evidence: the same smoke call afterwards returned exactly `{"code": "FORBIDDEN", "message": "role case_worker may not do
  this"}`; `tests/test_tools.py::test_req14_business_errors_are_json_tool_errors` parses the whole text with `json.loads`.

### 5. Verification: do the tests catch a real bug? (CP3, 3 Dec)
- Prompt (my rule): "Never claim a test passed without running it."
- What was done: after 80/80 passed, the agent deliberately disabled the funds check in `approve_request`
  (`if False and available < amount`) and re-ran the suite, then restored it with `git checkout`.
- Result: exactly the two funds tests failed (`test_ac02_req07_approval_beyond_available...`,
  `test_req07_submitting_beyond_available...`); after restoring, 80 passed. Evidence: pytest output in the CP3 summary.

### 6. Verification: breaking each protection on purpose; a blind spot in the agent's own test (CP4, 3 Dec)
- Context: to show the concurrency and stdout tests can fail, the agent broke each protection on purpose, ran the tests,
  and restored the code with `git checkout` (nothing was committed in a broken state).
- Results:
  - Funds check moved outside the lock: 5 of 10 parallel approvals succeeded (`assert 5 == 1`): an overspend, caught.
  - `BEGIN` instead of `BEGIN IMMEDIATE`: 1 approved, the other 9 crashed with "database is locked" (no clean
    INSUFFICIENT_FUNDS): caught.
  - A stray `print("debug: starting")` in the server: **not caught** by the agent's first AC-15 test, which read stdout
    only until the expected reply. Python block-buffers `print` on a pipe and flushed the stray line at exit, after the test
    stopped reading. The agent changed the test to read stdout to the end; it then failed with `JSONDecodeError` on the
    stray line, and passed again once the print was removed.
- Evidence: the pytest outputs of each run (summarised above); final suite 84 passed.
