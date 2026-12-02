# Example 1: market research with ProductLab

A neutral, invented exercise: a short sourced overview of the market for reusable takeaway coffee cups.

## Files

| File | Purpose |
|---|---|
| `briefing.json` | The briefing spec (name, request, criteria, brief text, budget) accepted by `productlab.py new` |
| `ILLUSTRATIVE-REPORT.md` | Hand-written sample of the shape of a final report |

## Reproduce the safe part (no model call)

The engine path below is the one used by the skill. `ENGINE` is the folder where you cloned ProductStudio.

```sh
ENGINE=/path/to/ProductStudio
python3 "$ENGINE/ops/productlab.py" doctor
python3 "$ENGINE/ops/productlab.py" new demo-cups --spec "$ENGINE/examples/01-market-research-productlab/briefing.json"
python3 "$ENGINE/ops/productlab.py" show demo-cups
```

`new` writes `projects/demo-cups/` inside the engine folder (a validated profile and `BRIEF.md`). `show` prints the briefing, the budget and a `confirm_code` that changes whenever the briefing changes. The budget is left at the default ceilings (12 research web calls, 6 correction web calls, 20 per call, 30 total, 8 model calls, 1,000,000 tokens): they are ceilings, not targets.

## Run it (uses your subscriptions)

> Not runnable from a fresh public checkout in this release (see the release limitation in the main README). Validating the briefing works; the run itself is shown for the intended flow.

Only after `doctor` reports `certified: true` for your installation, from an Orca terminal (the engine refuses to start elsewhere):

```sh
python3 "$ENGINE/ops/productlab.py" start demo-cups --confirm <confirm_code>
python3 "$ENGINE/ops/productlab.py" status demo-cups
```

The run is strategy (Codex) then research (Claude, web read-only) then source checking then independent review (Codex), with at most two automatic corrections. If a usage limit is reached the run pauses with exit code 3 and `resume` continues it later. See [docs/productlab.md](../../docs/productlab.md).

## What the result means

A `GO` or `NO-GO` in the report is a proposal. It authorizes no development, spending or publication. A verified source proves that a page was reachable and contains the quoted text, not that the claim is true.
