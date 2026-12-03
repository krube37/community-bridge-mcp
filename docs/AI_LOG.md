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
