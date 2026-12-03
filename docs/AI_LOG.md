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
