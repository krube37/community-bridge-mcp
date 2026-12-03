# Community Bridge: emergency assistance funding over MCP

A headless MCP server (stdio) where case workers submit assistance requests, program managers approve or reject them,
finance records simulated payments, and every role reads requests and funding summaries, without overspending, double
effects or cross-nonprofit access. Python 3.12, official MCP Python SDK 2.3.0 (`MCPServer`, the 2.x name of FastMCP),
SQLite, Pydantic, pytest.

- Specification: [docs/SPEC.md](docs/SPEC.md) (v1 committed before any code; changes under "Revisions")
- Plan: [docs/PLAN.md](docs/PLAN.md) · AI workflow evidence: [docs/AI_LOG.md](docs/AI_LOG.md) · Time: [docs/TIME_LOG.md](docs/TIME_LOG.md)
- Assignment: [docs/ASSIGNMENT.md](docs/ASSIGNMENT.md)

## Setup, run, test

```bash
uv sync --frozen                                  # Python 3.12 + pinned dependencies from uv.lock
uv run python -m community_bridge.seed            # setup/reset: recreates data/community_bridge.db with seed data
STAFF_ID=np1-cw uv run python -m community_bridge.server   # start the stdio server as one fixture identity
uv run pytest -q                                  # all tests
uv run python scripts/demo_client.py              # demo: discover -> create -> approve -> pay -> summary
```

`COMMUNITY_BRIDGE_DB` overrides the database path. The server never creates or resets the database; reset is a separate
command. MCP client configuration (one entry per identity; the client launches the server over stdio):

```json
{ "mcpServers": { "community-bridge-case-worker": {
    "command": "uv", "args": ["run", "--directory", "/path/to/repo", "python", "-m", "community_bridge.server"],
    "env": { "STAFF_ID": "np1-cw", "COMMUNITY_BRIDGE_DB": "/path/to/repo/data/community_bridge.db" } } } }
```

Fixture identities: `np1-cw`, `np1-pm`, `np1-fin` (nonprofit np1 "Community Bridge"; funds `np1-fund-rent` 10,000.00,
`np1-fund-utilities` 5,000.00) and `np2-cw`, `np2-pm`, `np2-fin` (np2 "Harbor Relief Network"; `np2-fund-general` 8,000.00,
`np2-fund-transport` 2,500.00). Participants `np1-p1..3`, `np2-p1..3`.

## Key decisions (details and assumptions in the spec)

- **Money** is a decimal string at the interface ("300.00": > 0, at most 2 decimals, at most 100000.00), integer cents in
  storage, integer arithmetic only.
- **Balances are computed, not stored:** committed = Σ APPROVED, paid = Σ PAID, available = allocation − committed − paid,
  straight from the requests table, so they cannot drift from the requests.
- **Identity** is resolved once at server start from `STAFF_ID`; no tool takes an identity, role or nonprofit argument;
  every query filters by the caller's nonprofit and other nonprofits' records are `NOT_FOUND`. Missing/unknown identity:
  every tool answers `UNAUTHENTICATED`.
- **Errors** are MCP tool errors whose text is exactly JSON `{code, message, details?}`. Every failure leaves state
  unchanged (tests compare a full snapshot of `requests` and `audit_log` before and after).

## Competing approvals: how they are handled and how it was verified

`approve_request` runs in one SQLite transaction opened with `BEGIN IMMEDIATE`, which takes the database write lock before
anything is read. Inside it: re-read the request (still PENDING?), compute the fund's available amount, and only then
`UPDATE ... SET status='APPROVED' WHERE id=? AND status='PENDING'` plus the audit row. Writers therefore run one at a time,
and each one sees the effect of the previous one. Pay and reject use the same conditional update, so a repeat is
`INVALID_TRANSITION` with no second effect.

Verified by `tests/test_concurrency.py`: 10 threads, each with its own connection, released together by a barrier.
AC-12: ten $300.00 approvals against $500.00 available, over 5 fresh rounds → exactly 1 approved, 9 `INSUFFICIENT_FUNDS`.
AC-13: ten approvals of the same request → 1 success, 9 `INVALID_TRANSITION`, one audit row. To check the test can fail, the
protection was broken on purpose (then restored): with the funds check moved outside the lock, 5 of 10 were approved (an
overspend) and the test failed; with plain `BEGIN` instead of `BEGIN IMMEDIATE`, 9 approvals crashed with "database is
locked" instead of a clean error and the test failed (AI_LOG #6).

## Results (real output, 3 Dec 2026)

```
uv run pytest -q
84 passed in 3.65s
```

84 tests: service 43, money/identity/reset 31, MCP tool layer (in process) 6, concurrency 2, end to end over stdio 2. The
demo runs from a fresh reset and ends with `np1-fund-rent`: allocation 10000.00, committed 0.00, paid 300.00, available
9700.00. **Not run / not covered:** concurrency across separate OS processes (threads with separate connections were used;
SQLite locking is the same), load beyond 10 parallel approvals, the HTTP transport, other MCP clients than the SDK's own.

## Requirement → code → test

| REQ | Code | Tests |
|---|---|---|
| 01 identity from STAFF_ID | `identity.resolve_caller`, `server.build_server` | `test_req01_*`, `test_ac09_req01_*`, `test_ac14_*` |
| 02 nonprofit scoping | `service._load_request` + `nonprofit_id` filters | `test_ac08_req02_*`, `test_req02_*`, `test_ac14_*` |
| 03 roles | `service._require_role` | `test_ac07_req03_*`, `test_req03_all_roles_can_read` |
| 04 no permission from args/text | tool signatures in `server.py` | `test_req04_*`, `test_ac11_req04_*` |
| 05 create, nothing reserved | `service.create_request` | `test_ac01_*`, `test_req07_submitting_*`, `test_req05_schema_*` |
| 06 exact money | `money.parse_amount`, `format_cents` | `test_req06_*`, `test_ac10_req06_*` |
| 07 atomic approve + funds | `service.approve_request`, `db.write_transaction` | `test_ac01_*`, `test_ac02_req07_*`, `test_req07_*` |
| 08 reject | `service.reject_request` | `test_ac06_req08_*`, `test_req08_*` |
| 09 pay once | `service.record_payment` | `test_ac01_*`, `test_ac04_req09_*` |
| 10 invalid transitions | conditional updates, `service._invalid_transition` | `test_ac03_*`, `test_ac04_*`, `test_ac05_req10_*`, `test_ac13_*` |
| 11 no overspend under concurrency | `BEGIN IMMEDIATE` in `db.write_transaction` | `test_ac12_req11_*`, `test_ac13_*` |
| 12 reads and summaries | `service` read functions, `server` tools | `test_req12_*`, `test_req03_all_roles_can_read` |
| 13 audit per transition | `service._audit` | `test_ac01_*` (trail), `test_ac13_*` |
| 14 structured errors, no change | `errors.AppError`, `server.error_result` | `test_req14_*`, snapshot checks in failure tests |
| 15 logs off stdout | `server.main` logging to stderr | `test_ac15_req15_*` |
| 16 reset separate from start | `seed.reset_database` / `python -m community_bridge.seed` | `test_req16_*` |
| 17 no edits after submit | no edit tool; only transition columns updated | `test_req17_*`, `test_req12_tools_are_discoverable_*` |

## Limitations and deferred work

- No idempotency key on `create_request`: a retried create makes a second Pending request (next step: client key).
- No separation of duties beyond roles (one person cannot hold two roles in the seed, but nothing else is enforced).
- Single identity per server process (stdio); production would map an OAuth token per request (SPEC §8).
- `list_requests` returns at most 200 rows, no pagination. Funds are fixed, undated and cannot be topped up.
- Out of scope by the assignment: UI, real payments, OAuth, hosting, LLM integration, resources/prompts, intake,
  partial payments, cancellations, refunds.

## Time spent

About **22 minutes** of agent work by the clock (well under the 3-hour cap), plus my own reading and answering at the four
checkpoints; waiting time between checkpoints is not counted. Per-phase log: [docs/TIME_LOG.md](docs/TIME_LOG.md).

## AI workflow (summary; evidence in docs/AI_LOG.md)

I directed a Claude Code agent remotely and approved each checkpoint (questions, spec, core, final). Three examples:
1. **Requirements:** the agent proposed eight assumptions with a recommendation each; I accepted seven and changed the
   per-request cap from $1,000,000.00 to $100,000.00 (SPEC REQ-06). (AI_LOG #2)
2. **Implementation:** my brief said "FastMCP"; the agent checked the installed SDK, found 2.x had renamed it to
   `MCPServer`, and asked; I chose 2.3.0. It then found the SDK prefixes raised tool errors with text, which broke the
   JSON error contract, read the SDK source and returned the error result directly instead. (AI_LOG #3, #4)
3. **Verification:** the agent broke each protection on purpose to prove the tests catch it. This exposed a blind spot in
   its own stdout test (a stray `print` passed because Python flushed it after the test stopped reading); the test was
   fixed to read stdout to the end and now fails on that print. (AI_LOG #5, #6)
