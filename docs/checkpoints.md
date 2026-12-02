# Checkpoints and resuming

Long runs are interrupted by usage limits, timeouts and crashes. The design goal is to resume without repeating verified work and without resending a call whose result is unknown.

## What is saved

- A **receipt** per model call, written before the call is sent (`*.receipt.json`) with the role, provider, model, effort, input hash, schema hash, instructions hash, timeout and, once the process starts, its pid. The prompt, the raw events and stderr are stored next to it; the answer is stored with its SHA-256.
- **Run state** (`state.json`) with atomic writes and a project lock: status, call list, corrections, verified commits, baseline.
- In ProductLab research, partial events are written to disk during the call so partial evidence survives.

## Rules

| Situation | Behaviour |
|---|---|
| Call completed earlier | Replayed from disk if the input, schema and instructions hashes match. Output tampering is detected by hash |
| Input changed | Replay refused ("input changed") |
| Usage limit | Receipt marked `rate_limited`; run status `rate_limited`; `resume` retries the call explicitly later |
| Timeout | Checkpoint kept; no automatic retry. ProductLab allows one explicit new attempt per role after a verified timeout (process ended, no result, identical input) |
| Call submitted but outcome unknown (crash, no output) | `uncertain` / `stopped_uncertain`. Never resent automatically |
| Call never started (no pid in the receipt) | `not_sent`: does not count against the call limit |
| Pin or inputs changed | No call and no new verdict; checkpoint untouched |

Not resending an uncertain call blocks *automatic* duplicates. It is not a guarantee that the provider executed the call exactly once.

## Resuming

- ProductLab: `productlab.py resume <project> <run>`. Accepted phases are not repeated; a rejected review is not repeated on the same input.
- ProductDev: `productdev.py status <project> [run]` to see state; `resume <project> <run>` only for `rate_limited`. A consultation is resent unchanged (the packet hash must still match); a development run goes back to its previous status and you re-run `review`.
- A terminal indicator prints role, phase and elapsed time every 30 seconds while a call is in flight (local only, no model call).

## Limitations

Quota is not read by the runner; it is discovered on refusal. Live events during non-research calls are not written to disk, so an active call and a stuck one are hard to tell apart (a read-only `probe` tool exists only in the Experimental branch).
