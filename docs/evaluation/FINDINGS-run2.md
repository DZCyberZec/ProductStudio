# Candidate C (commit cf44df9): what was observed, and what it does not show

Not a certification. Small, internal, non-repeatable observations to decide whether to use the candidate in real work.

## What was done
- Three sessions with the same request, model (`claude-sonnet-5-5`), effort (high), no web and no GPT: **A** Claude without the skill, **B** the previous skill (engine-2), **C** the candidate (engine-3).
  One answer per variant. A reviewer agent scored the answers blind with `RUBRIC.md`. Order: C, then B, then A (A clearly last); the gap between C and B was small.
- One professional session with C on a concrete commercial case (a manufacturer weighing a foreign market), web and two GPT consultations authorized, ceilings 40 searches, 50 pages, 2 consultations.

## Limits of the comparison (why it proves little)
- One answer per variant; one reviewer; no repetition, so the C-over-B difference may be noise.
- A had no workspace `CLAUDE.md` and no skill; B and C ran different engine copies. The global `CLAUDE.md`, hooks and notes folder were common to all.
- All three stayed at the level of categories of opportunity without web research; none named a concrete market or buyer, and B and C still ended by asking the owner for a figure.
- The professional session was read by the coordinator only (no independent review). Its figures are assumptions and part of its evidence is search snippets; the answer says so.
- Page and search counts come from the main log; subagent fetches are not visible to `transcript_metrics.py`.
- Memory: the selective-memory rule lives in `SKILL.md` and so travels with any installation of the skill. The test workspace additionally has a `CLAUDE.md` with the same scope. No session was run without that file,
  so it is **not verified** that the skill alone beats the global "read the index first" instruction. If real use shows it does not, the fix to evaluate is a scoped note in the workspace, and only then a global change.

## Consultations from shell
Two GPT consultations were launched from a shell in the background (the session had no Orca terminal for its folder). Receipts in the engine state show for both: Codex with an explicit model and effort and no fallback,
`api_spend_usd` 0, budget `gpt_calls: 2` with 2 turns and 1 attempt each, shell tool and web disabled, project documents not loaded, ChatGPT login forced, exit code 0. The recorded terminal handle is that of the coordinating session, not
a terminal of the project workspace: the procedure expected the latter. Nothing else deviates.

## Method examples
The worked examples in `methods/` were reviewed for category bias: B2B and consumer, small and large, service and product examples are both present; no objectively distorted example was found, so none was changed.
