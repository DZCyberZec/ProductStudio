# Multi-agent work

"Multi-agent" here means different models and sessions with separate roles. It does not mean many workers running in parallel, except in the Experimental branch.

## Stable

**ProductLab.** Three roles in sequence, coordinated by a script: strategy (Codex), research (Claude, read-only web), independent review (Codex). Research and review are different identities. State changes are protected by a per-project lock. No role starts another agent.

**ProductDev.**
- Claude (your interactive session) coordinates, codes, tests and drives the browser.
- GPT is a single independent counterpart whose expertise is chosen per question (strategy, product, UX, architecture, security, review). There is no agent per role.
- No sub-agents in a development run, by instruction, except for narrow specialist cases when warranted: a design skill for a new screen, an accessibility review for a changed UI, a security review for risky areas, an explorer for large unknown code.
- Work is sequential: one run, one worktree, one commit verified at a time.

Shared rules: the reviewer never fixes the work it assesses; nothing is parallel on the same files; a model cannot start another model chain; at most two corrections.

## Experimental (branch `experimental`, level L, not validated end to end)

A coordinator above several M runs for a whole product: a product plan with increments, dependencies (ordered with `graphlib`), a single owner approval of the mandate, disjoint file ownership (`owns`) per increment, up to 4 concurrent workers (default 2) through a `claude-cli` backend, serialized integration with replay of commits, quality profiles FAST, BALANCED and STRICT, and risk classification from the real diff.

In the live test two Claude CLI workers did start in the same second with disjoint files. The full flow to acceptance, integration and delivery was **not** completed and the test did not pass. Details, including what was validated live, only deterministically, or not at all: `docs/experimental-level-l.md` on the `experimental` branch.

| Capability | Stable | Experimental |
|---|---|---|
| Independent GPT opinion and review | Yes | Yes |
| Single run, single worktree | Yes | Yes |
| Product plan with several increments | No (split by hand into M runs) | Yes, not validated end to end |
| Concurrent workers | No | Yes (`claude-cli`), validated live only for starting two workers on disjoint files |
| Quality profiles FAST/BALANCED/STRICT | No | Yes, partly validated live |
| Orca orchestration as worker backend | No | No (not integrated) |
