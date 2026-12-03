# Implementation plan

Ordered tasks from SPEC §7. Each has a gate: its tests written and passing (full suite run, real output) before the next
starts. Status as of submission.

| # | Task | Depends on | Done when (gate) | Status / evidence |
|---|---|---|---|---|
| T1 | Money parse/format (REQ-06) | – | valid/invalid amount tests pass; no float anywhere | done: `test_money_identity.py` |
| T2 | Schema + seed/reset command (REQ-16) | T1 | reset twice gives identical seed; server never creates or resets the DB | done: `test_req16_reset_recreates_the_same_seed` |
| T3 | Identity from `STAFF_ID` (REQ-01, REQ-04) | T2 | known/missing/unknown tests pass | done: `test_req01_*` |
| T4 | Service: reads, create, approve, reject, pay; transactions, conditional updates, audit (REQ-02..14, 17) | T1–T3 | AC-01..AC-11 pass; each failure case asserts "state unchanged" | done: `test_service.py` (CP3: 80 passed) |
| T5 | Concurrency (REQ-11) | T4 | AC-12/13 pass over 5 rounds; a deliberately broken lock makes them fail | done: `test_concurrency.py`; deliberate-bug runs in AI_LOG §3 |
| T6 | MCP server over stdio, thin wrapper, logs on stderr (REQ-12, 14, 15) | T4 | tools discoverable with output schemas; errors are pure JSON; E2E AC-14/15 pass | done: `test_tools.py`, `test_e2e_mcp.py` |
| T7 | Demo client script | T6 | runs from a fresh reset and prints the AC-01 summary | done: `scripts/demo_client.py` |
| T8 | README: commands, requirement map, results, limitations, time, AI workflow | T1–T7 | every REQ has code + test references | done: `README.md` |
| T9 | Requirement change (spec v2): idempotent create (REQ-18) | T4 | spec revised and committed before code; AC-16..18 pass incl. 10 parallel retries; a broken lock fails AC-18 | done: commit `0ae3106` (spec), `test_*_req18_*` |

**How work was delegated and reviewed (AI agent):** I directed a Claude Code agent one checkpoint at a time (CP1
questions, CP2 spec, CP3 core, CP4 rest), each scoped by the spec's REQ/AC IDs with "do not add anything beyond the
assignment". At each checkpoint I reviewed a short summary plus the real test output before approving the next step. The
agent was required to prove failure paths, not just happy paths ("state unchanged" assertions) and to show that the tests
fail when the protection is removed (deliberate-bug runs, AI_LOG §3).
