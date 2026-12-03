# CLAUDE.md: project rules for the Community Bridge MCP take-home

The assignment is `docs/ASSIGNMENT.md`. The specification (`docs/SPEC.md`) is the source of truth for behaviour; code and
tests follow it. Keep everything simple and readable: the follow-up interview traces requirements through spec, code and
tests. Do not add anything beyond the assignment.

## How we work
- The human (Hemanth) directs a Claude Code agent remotely and approves each checkpoint before the next phase:
  CP1 questions + assumptions; CP2 SPEC.md (committed as "docs: initial specification v1" only after approval, before any
  code); CP3 core done with test output; CP4 everything done, push only after approval.
- Hard cap: 3 hours of active work. Log real active time per phase in `docs/TIME_LOG.md`. Near the cap: stop features,
  finish tests, docs and limitations.
- Changes to the spec after v1 go in SPEC.md's "Revisions" section with the reason.

## Honesty rules
- Never claim a test passed without running it; paste real output. Report failures and unrun checks.
- `docs/AI_LOG.md` is truthful: real examples as they happen (prompt excerpt, result, what was corrected, the evidence used
  to verify). Never invent an AI mistake.

## Technical rules
- Python 3.12, the official MCP Python SDK 2.3.0 (`MCPServer`, which is FastMCP renamed in SDK 2.x; owner's choice on 3 Dec
  over 1.30.0), SQLite (stdlib `sqlite3`), Pydantic, pytest. Pinned dependencies (uv + `uv.lock`; `uv sync --frozen`).
- Money: amounts are strings like "300.00" at the interface, stored as integer cents. Reject <= 0, more than 2 decimals,
  non-numeric and absurdly large values. Never use float for money.
- Fund maths: available = allocation - committed - paid. Submit reserves nothing; approve moves the amount into committed;
  pay moves it from committed to paid.
- Approval is one write transaction (`BEGIN IMMEDIATE`): re-check status PENDING and available >= amount, then update.
  Proven by a concurrency test (parallel approvals competing for the last funds: exactly one wins, no overspend).
- State changes use conditional updates (`... WHERE status = <expected>`). Repeated approve/reject/pay returns a structured
  INVALID_TRANSITION error and leaves state unchanged.
- Identity: the `STAFF_ID` environment variable, resolved server-side to role + nonprofit. Missing/unknown: reject. Tool
  arguments, prompts and stored text never change identity or permissions. Every query is scoped to the caller's nonprofit;
  another nonprofit's records are NOT_FOUND.
- Structured errors (code + message). Invalid or unauthorized actions leave state unchanged.
- Logs go to stderr or a file, NEVER stdout (stdout is the MCP stdio channel).
- The setup/reset command is separate from server startup.
- A small audit table records each transition (request, from, to, actor, time).
- Requirement IDs (REQ-xx) are referenced in tests; the README has a requirement -> code -> test map.
