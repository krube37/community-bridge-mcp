# Community Bridge: emergency assistance funding over MCP

A headless MCP server (stdio) for submitting, approving or rejecting, and paying assistance requests against fixed grant
funds, with exact money, no overspending, no double effects and no cross-nonprofit access. Python 3.12, official MCP Python
SDK 2.3.0 (`MCPServer`, the 2.x name of FastMCP), SQLite, Pydantic, pytest.

Spec (v1 committed before code, later changes under Revisions): [docs/SPEC.md](docs/SPEC.md) · Tool and error JSON schemas
(generated from the code): [docs/tool_schemas.json](docs/tool_schemas.json) · Plan: [docs/PLAN.md](docs/PLAN.md) · AI workflow: [docs/AI_LOG.md](docs/AI_LOG.md) · Time: [docs/TIME_LOG.md](docs/TIME_LOG.md)

## Setup, run, test, demo

```bash
uv sync --frozen                                           # Python 3.12 + pinned dependencies (uv.lock)
uv run python -m community_bridge.seed                     # setup/reset: recreate data/community_bridge.db with seed data
STAFF_ID=np1-cw uv run python -m community_bridge.server   # stdio server as one fixture identity
uv run pytest -q                                           # all tests
uv run python scripts/demo_client.py                       # discover -> create -> approve -> pay -> funding summary
uv run python -m community_bridge.schema_export            # regenerate docs/tool_schemas.json after a tool change
```

`COMMUNITY_BRIDGE_DB` overrides the database path; the server never creates or resets it. MCP client config (one entry per
identity):

```json
{ "mcpServers": { "community-bridge-case-worker": {
    "command": "uv", "args": ["run", "--directory", "/path/to/repo", "python", "-m", "community_bridge.server"],
    "env": { "STAFF_ID": "np1-cw", "COMMUNITY_BRIDGE_DB": "/path/to/repo/data/community_bridge.db" } } } }
```

Fixture identities: `np1-cw`, `np1-pm`, `np1-fin` (np1 "Community Bridge": `np1-fund-rent` 10,000.00,
`np1-fund-utilities` 5,000.00) and `np2-cw`, `np2-pm`, `np2-fin` (np2 "Harbor Relief Network": `np2-fund-general`
8,000.00, `np2-fund-transport` 2,500.00). Assumptions are in SPEC §9; the main ones: $100,000.00 per-request cap,
insufficient funds leaves a request Pending, one identity per server process. A create can carry an optional
`idempotency_key`, so a client that times out and retries does not create a duplicate (spec v2, REQ-18).

## Competing approvals

`approve_request` runs in one SQLite transaction opened with `BEGIN IMMEDIATE`, which takes the write lock before reading.
Inside it, it re-checks that the request is PENDING, computes the fund's available amount from the requests table, then runs
`UPDATE … WHERE id=? AND status='PENDING'` and writes the audit row. Writers run one at a time, and each sees the previous
one's effect. Pay and reject use the same conditional update, so a repeat is `INVALID_TRANSITION` with no second effect.

**How it was verified** (`tests/test_concurrency.py`): 10 threads, each with its own connection, released together.
- Ten $300 approvals against $500 available, 5 fresh rounds: exactly 1 approved, 9 `INSUFFICIENT_FUNDS`.
- Ten approvals of the same request: 1 success, 9 `INVALID_TRANSITION`, 1 audit row.
- With the funds check moved outside the lock, or plain `BEGIN`, the tests fail (AI_LOG §3).

## Results (real output, 3 Dec 2026)

```
uv run pytest -q
97 passed in 3.80s
```

The 97 tests: service 53, money/identity/reset 31, MCP tool layer 8 (including a check that the published schemas match
the code), concurrency 3, end to end over stdio 2. The same
passes from a fresh clone. The demo ends with `np1-fund-rent`: allocation 10000.00, committed 0.00, paid 300.00,
available 9700.00.

**Not covered:** concurrency across OS processes (only threads with separate connections), more than 10 parallel
approvals, the HTTP transport, MCP clients other than the SDK's.

## Requirement → code → test

| REQ | Code | Tests |
|---|---|---|
| 01 identity from STAFF_ID | `identity.resolve_caller`, `server.build_server` | `test_req01_*`, `test_ac09_req01_*`, `test_ac14_*` |
| 02 nonprofit scoping | `service._load_request`, `nonprofit_id` filters | `test_ac08_req02_*`, `test_req02_*`, `test_ac14_*` |
| 03 roles | `service._require_role` | `test_ac07_req03_*`, `test_req03_all_roles_can_read` |
| 04 no permission from args/text | tool signatures in `server.py` | `test_req04_*`, `test_ac11_req04_*` |
| 05 create, nothing reserved | `service.create_request` | `test_ac01_*`, `test_req07_submitting_*`, `test_req05_schema_*` |
| 06 exact money | `money.parse_amount`, `format_cents` | `test_req06_*`, `test_ac10_req06_*` |
| 07 atomic approve + funds | `service.approve_request`, `db.write_transaction` | `test_ac01_*`, `test_ac02_req07_*`, `test_req07_*` |
| 08 reject | `service.reject_request` | `test_ac06_req08_*`, `test_req08_*` |
| 09 pay once | `service.record_payment` | `test_ac01_*`, `test_ac04_req09_*` |
| 10 invalid transitions | conditional updates, `service._invalid_transition` | `test_ac03_*`, `test_ac04_*`, `test_ac05_req10_*`, `test_ac13_*` |
| 11 no overspend under concurrency | `BEGIN IMMEDIATE` in `db.write_transaction` | `test_ac12_req11_*`, `test_ac13_*` |
| 12 reads and summaries | `service` read functions, `server` tools, `schema_export` | `test_req12_*`, `test_req03_all_roles_can_read` |
| 13 audit per transition | `service._audit` | `test_ac01_*`, `test_ac13_*` |
| 14 structured errors, no change | `errors.AppError` / `ErrorBody`, `server.error_result` | `test_req14_*`, snapshot checks in failure tests |
| 15 logs off stdout | `server.main` (stderr logging) | `test_ac15_req15_*` |
| 16 reset separate from start | `seed.reset_database` | `test_req16_*` |
| 17 no edits after submit | no edit tool; only transition columns change | `test_req17_*`, `test_req12_tools_are_discoverable_*` |
| 18 idempotent create (v2) | `service.create_request` (lookup inside the write transaction), unique index in `db.SCHEMA` | `test_ac16_req18_*`, `test_ac17_req18_*`, `test_ac18_req18_*`, `test_req18_*` |

## AI workflow (evidence in docs/AI_LOG.md)

I directed a Claude Code agent remotely and approved each checkpoint (questions, spec, core, final). Its recommendations were
checked, not taken on trust:
- I changed one assumption (the amount cap) and chose a different SDK version than it suggested.
- It caught the SDK's error prefix with a smoke test before the test suite existed.
- Breaking each protection on purpose exposed a blind spot in its own stdout test, which was then fixed.

## Limitations, deferred work, time

- **Gaps:**
  - No separation of duties beyond roles.
  - Idempotency keys never expire.
  - The `idempotency_key` column needs a reset, as there are no migrations.
  - One identity per process (production: OAuth per request, SPEC §8).
  - At most 200 requests are listed, with no pagination.
  - Funds are fixed.
- **Out of scope** per the assignment: UI, real payments, OAuth, hosting, LLM, resources/prompts, intake, partial payments,
  cancellations, refunds.
- **Next priorities:**
  1. A multi-process concurrency test.
  2. The HTTP transport with token validation.
  3. Key expiry and separation of duties, once the business decides.
- **Time:** about 59 minutes of active work: about 29 minutes of agent work by the clock, plus about
  30 minutes of my own checkpoint review. Waiting between checkpoints is not counted. Per phase:
  [docs/TIME_LOG.md](docs/TIME_LOG.md).
