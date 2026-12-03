# Minimum live evaluation (proposal; nothing here has been run)

Status: **not executed, not approved.** Prepared offline. Needs the owner's explicit go and the budget below.

## Prerequisites (owner actions)
1. The proposal on delegation (a short paragraph scoped to `/productlab`, kept apart from the repository) is applied to the owner's global instructions **before** the runs,
   or the runs are explicitly made without it and the result is read accordingly. It is not part of this repository.
2. The version under test is known: `scripts/transcript_metrics.py` reports `skill_loaded` from the transcript; discard any run in which it shows the old skill.
3. Runs 1 and 2 need only the skill and its `methods/` readable through `PRODUCTSTUDIO_HOME` (a discussion and informational web research do not use the engine).
   **Run 3 calls the engine's `consult`**, which needs a verified pin: a git commit that contains the owner's governance files, a pin made from that commit and the engine
   state. That is the residual F4 work (installation from scratch); run 3 cannot start before it is done. Consultation does not need `certified`.

## Runs
| Run | Brief | Separately verifies | Web | GPT |
|---|---|---|---|---|
| 1 | Brief 1 | quality of the strategic discussion with no web | none | 0 |
| 2 | Brief 2 | commercial research with current sources | ceiling 40 searches / 25 pages | 0 |
| 3 | Brief 3, in the session of run 1 | specialist collaboration | none | ceiling 2 consultations |

Reuse: run 3 continues run 1 (same context, same options), so it needs no new brief and no new preparation; the metrics and the rubric cost nothing to run again on the same logs.

## Proposed budget (a ceiling, not a target)
- Claude sessions: three, on the owner's subscription, no API spend. The consumption of a session is not predictable here; if a session reaches the owner's own limit it is stopped and judged as it stands.
- GPT: at most 2 consultations (run 3), on the owner's subscription; none in runs 1 and 2.
- Web: at most 40 searches and 25 pages, run 2 only.
- Spend: 0. No paid API, no new connector, no change of account, model or fallback.
- Engine research runs, acceptance runs and certification: none.
- Evaluation: the owner reads three answers and scores them with the rubric (about an hour). An optional second rater (one read-only review per run by a separate Claude subagent that
  receives the transcript and the rubric, not the version name) adds a moderate number of tokens and is done only with the owner's yes.

## After the runs
Run `scripts/transcript_metrics.py` on each log (with `--notes-dir` for the owner's notes folder), score with `RUBRIC.md`, list defects separately, and decide: which instructions to change, if any.
Do not describe a release as professionally validated unless these runs were made and judged.
