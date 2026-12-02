# ProductDev Experimental: level L (Experimental Preview)

**Status: Experimental Preview. The live test of level L was NOT passed. No certification exists for it. Do not use it on real products.**

This page is a complete account of what was tested, what worked, what did not, and what was never exercised. It is published so you can judge the preview on evidence. Release: `v0.2.0-experimental.1`, published as a pre-release from the `experimental` branch. The Stable release (v0.1.0) does not contain level L.

## What level L is

A coordinator above several M runs for a whole product: a product plan with increments and dependencies, one owner approval of the mandate, disjoint file ownership per increment, optional concurrent workers, serialized integration with replay, quality profiles (FAST, BALANCED, STRICT), risk classification from the real diff, technical debt triage, differential re-review, budgets and a report. It adds no GPT calls of its own: GPT is used for one planning consultation and for the reviews of the increments. It is a coordinator, not an orchestrator. Every increment is an ordinary M run with all the Stable gates.

## How it was tested

One live test on a **synthetic** product (a small task-list application created for the test; no real data, no push, no merge, ProductLab and other projects untouched). The owner role was **simulated by the coordinating agent**, and the evidence says so. Three components: A (model and API, critical, with a seeded critical defect), B (a small web page checked at 390 px width, with a seeded non-blocking defect), C (counters, depending on A and B).

## Verdict

**Not passed.** Component B received a REVISE verdict from the independent review with the automatic corrections exhausted, and was delivered as not approved. After one further, authorized manual correction of B and a new run with the correction limits intact, a confirmation call returned REVISE again, with two medium findings. As agreed beforehand, no further call or correction was made. Because B was not accepted, component C, the replay of combined work, integration with combined tests and delivery into the root checkout were never executed live.

## What was validated

| Capability | Live-validated | Deterministic-only | Not validated |
|---|---|---|---|
| Planning consultation and a single owner approval | Yes | | |
| Two concurrent `claude-cli` workers started in the same second, on disjoint files | Yes (first-pass durations 21 s and 36 s) | | |
| Disjoint file ownership (`owns`) | Yes (two workers, no conflicts) | Yes | |
| Dynamic risk classification on the real change | Yes (a security change turned a component critical, with blocking review and limited corrections) | Yes | |
| Quality profiles STRICT and BALANCED, with `high` and `medium` reasoning | Yes | Yes | FAST |
| Detection of the seeded critical defect in component A, and closure (ACCEPT) | Yes | | |
| Replay of one increment on top of a provisional one | Yes (one replay) | Yes (integration of parallel branches, conflict, broken combined tree) | |
| Pause and resume on a real usage limit | Yes (4 GPT calls were refused by the usage limit and not executed) | Yes | |
| Session ceiling on GPT calls | Yes | Yes | |
| AliasMode browser check at 390 px | Yes | Yes (fake MCP server) | |
| Differential re-review | | Yes (verified by tests only; never validated with a real GPT run) | Live behaviour |
| Technical-debt triage | | Yes | Live behaviour |
| Invalidation of criteria and resume | | Yes | Live |
| Worktree lifecycle classification and cleanup | | Yes | Live |
| Report, probe | | Yes | `probe` on a live call |
| Crash-and-resume, delivery into the root checkout | | Yes (confirmation, refusal on a dirty checkout) | Live |
| Resume from a clean shell | | | Not exercised live |
| Component C, integration with combined tests, delivery | | | **Never executed live** |
| `codex-cli` and Orca-orchestration worker backends | | | Not integrated / not proven live |
| Native sub-agents of Claude Code as workers | | | Not integrated; a session feature |
| Behaviour of worker permission rules in the Claude CLI | | | How the CLI applies them is not verified live |
| Claude quota under 2 to 3 concurrent workers | | | Not measured |

"Deterministic-only" means unit tests on separate fixtures (334 green on the frozen engine files), with simulated GPT answers. It is not a live test and does not show that real model behaviour matches.

## Measurements (aggregate only)

- GPT calls sent: 8 (1 planning, 7 reviews). 4 further calls were refused by the usage limit and were not executed.
- GPT tokens, aggregated across calls: 139,298 input and 10,216 output.
- Total GPT call time: about 364 s.
- Session time from the plan to the last verdict: 188 minutes, of which 151 minutes were waiting for simulated-owner messages and 37 were active model and tool time.

The original logs, receipts and state of the test run are not published. Only these aggregate figures and the findings below are.

## Findings of the test, corrected in the engine (with tests)

- The worker environment lacked `USER`; the subscription login lookup of the Claude CLI needs it (found live).
- A brief placed outside the adapter's folder could not be read.
- A deny rule that was too broad (the home folder) cancelled the permission to write in the worktree.
- Worktrees created inside an Orca-managed folder were classified as Orca's own.
- Repeating `verify` on a run that was already in the `verified` state was mishandled; fixed.
- A session ceiling on GPT calls (`PD_CALL_CEILING`) was added, tighter than the mandate's budget.

## Findings still open on component B

Not corrected, because no call or correction was left: validation of the `Host` header also on GET; expiry measured from the start of the request; non-ASCII tokens with `compare_digest`; a test of the expiry that was too wide; evidence for the long-title case that had to come from the runner's browser. (The long-title layout was checked separately in the browser at 390 px: the page did not overflow.)

## Why it is published anyway

A failed test with its evidence is more useful to others than silence, and the engine around it, the deterministic parts and the real defects found live are reusable. The preview exists to let people read the design and try it on synthetic projects, under their own responsibility.

## Conditions of use

- Synthetic projects only.
- Quality profiles are hypotheses to be tested, not measured results.
- The level L live test must be repeated in full before any certification claim; until then `live_collaudo_passed` stays false.
- Merge, push, deploy and publication are never performed by the engines.

## Worker safety notes

`product worker` accepts only `claude-cli` and `sequential`. The worker gets path-scoped tools, no git (commit and integration are done by the engine within the declared ownership), and explicit refusals for the state folder and credentials folders. How the CLI enforces those rules is not verified live. A worker that ends without a commit, fails or disappears sends the increment to the owner: there is no automatic reassignment.

## Example

[../examples/experimental-multiagent/README.md](../examples/experimental-multiagent/README.md)

## See also

[Stable documentation index](index.md) · [multi-agent](multi-agent.md) · [limitations](limitations.md)
