# Experimental example: a product plan with disjoint increments (level L)

> **Experimental Preview.** Level L did **not** pass its live test and must not be used on real products. This example shows the shape of a product plan and the commands, on a synthetic base. See [../../docs/experimental-level-l.md](../../docs/experimental-level-l.md).

A tiny synthetic product, "notes", is split into three increments:

| Increment | Owns (only paths it may change) | Needs |
|---|---|---|
| `storage` | `notes/storage/**`, `tests/storage/**` | none |
| `render` | `notes/render/**`, `tests/render/**` | none |
| `cli` | `notes/cli/**`, `tests/cli/**` | `storage`, `render` |

`storage` and `render` have non-empty, pairwise disjoint `owns`, so the coordinator may start them together (up to `parallel.max_workers`, here 2). `cli` waits for both. Integration is always serialized.

## Files

| File | Purpose |
|---|---|
| `plan.json` | The product plan: mandate (perimeter, budget), integration tests, increments |
| `fixture/`, `make-repo.sh` | The synthetic base repository |
| `ILLUSTRATIVE-status.md` | Hand-written sample of `product status` output |

## What was checked

`plan.json` was validated against the real `check_plan` function of the experimental code (3 increments, no cycle, scopes inside the perimeter, 4 distinct approved commands) with no model call. Nothing else in this example was executed: the planning consultation, workers, reviews and integration were **not run** for this example.

## Commands (from the experimental `dev/productdev.py`)

`PD` is `python3 dev/productdev.py` on the `experimental` branch. Use a throw-away state folder: `export PRODUCTDEV_STATE="$(mktemp -d)"`.

```sh
sh make-repo.sh /tmp/notes-demo/repo
PD project notes-demo --repo /tmp/notes-demo/repo
PD authorize notes-demo consult      # then repeat with --confirm CODE
PD authorize notes-demo develop      # then repeat with --confirm CODE
PD note notes-demo --kind request --file request.txt

# One planning consultation (calls GPT). Its id (for example c-001) goes in plan.json "plan".
PD consult notes-demo --mode plan --question-file question.txt --dry-run   # free: shows the packet
PD consult notes-demo --mode plan --question-file question.txt

PD product new notes-demo --plan plan.json        # shows mandate, ALL commands, dependencies, confirm_code
PD product approve notes-demo p-001 --confirm CODE   # the single owner approval
PD product advance notes-demo p-001               # baseline, verify, review, integrate; stops when code is needed
PD product worker notes-demo p-001 storage --decision backends     # which worker backends exist
PD product worker notes-demo p-001 storage --decision start --backend claude-cli
PD product status notes-demo p-001
PD product integrate notes-demo p-001             # combined tests
PD report notes-demo --product p-001              # calls, tokens, time, debt, worktrees
```

`request.txt` and `question.txt` are yours to write: the owner's words, and the question for the planning consultation. They are intentionally not included, because a real product needs real words.

Worker backends accepted by the product command are `claude-cli` and `sequential` (the coordinator works alone, never presented as parallel). Delivery into your checkout needs `PD product deliver` with the owner's code and is not shown here.

## Honest status of each step

See the table in [../../docs/experimental-level-l.md](../../docs/experimental-level-l.md#what-was-validated). In the live test, the planning consultation, the single approval and the concurrent start of two workers worked; the integration and delivery of the whole product were never completed.
