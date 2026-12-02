# Example 3: a bug fix with ProductDev Stable (level S)

A tiny synthetic repository with one bug: `calc.add(a, b)` returns `a - b`. The example walks through a level S run, the lightweight path for a circumscribed fix.

## Files

| File | Purpose |
|---|---|
| `fixture/` | The synthetic repository: `calc/ops.py` (the bug) and `tests/test_ops.py` (two failing tests) |
| `make-repo.sh` | Copies the fixture into a new directory and creates the base commit on `main` |
| `spec.json` | The SPEC of the run: request, level, brief, criteria, setup, tests, base, plan, ui |
| `request.txt` | The owner's request in their own words, recorded with `note` |
| `ILLUSTRATIVE-DELIVERY.md` | Hand-written sample of a `DELIVERY.md` |

## What was verified for this example

The steps up to and including the second `verify` were executed against the code of this repository with a temporary state folder, with no model call: the baseline `verify` is red (exit code 1), and after the one-line fix the second `verify` is green. The `review` step sends a packet to GPT through Codex and was **not** executed here.

## Steps

Set a throw-away state folder so nothing lands in your real `~/.productdev`:

```sh
ENGINE=/path/to/ProductStudio
export PRODUCTDEV_STATE="$(mktemp -d)"
PD="python3 $ENGINE/dev/productdev.py"
EX="$ENGINE/examples/03-productdev-bugfix"

sh "$EX/make-repo.sh" /tmp/calc-demo/repo
$PD doctor
```

1. Register the project and give the two consents the run needs (`authorize` shows the grant and a code, then you repeat it with `--confirm`):

```sh
$PD project calc-demo --repo /tmp/calc-demo/repo
$PD authorize calc-demo consult          # prints grants and confirm_code
$PD authorize calc-demo consult --confirm <code>
$PD authorize calc-demo develop
$PD authorize calc-demo develop --confirm <code>
```

`consult` is needed because every run ends with an independent GPT review. `develop` allows runs and the approved commands in worktrees of this repository.

2. Record the request and create the run:

```sh
$PD note calc-demo --kind request --file "$EX/request.txt"
$PD new calc-demo --spec "$EX/spec.json"      # prints run id (r-001) and confirm_code
$PD approve calc-demo r-001 --confirm <code>  # the single approval
```

3. Create a dedicated worktree (never the main checkout) and record the baseline:

```sh
git -C /tmp/calc-demo/repo worktree add -b productdev/r-001 /tmp/calc-demo/wt main
$PD verify calc-demo r-001 --worktree /tmp/calc-demo/wt   # baseline: tests fail, as expected
```

4. Fix `calc/ops.py` (`return a + b`), commit in the worktree, verify again:

```sh
$PD verify calc-demo r-001 --worktree /tmp/calc-demo/wt   # status: verified
```

`verify` runs the approved test commands in a macOS sandbox with a minimal environment and no network. A red verification consumes one of at most two corrections.

5. Independent review (calls GPT, counted, at most 3 review calls per run):

```sh
$PD review calc-demo r-001 --worktree /tmp/calc-demo/wt
```

The result is `completed`, `completed_with_notes`, `changes_requested`, or `delivered_not_approved`; `DELIVERY.md` is written in the run folder. Merge, push and deploy never happen automatically.

6. After your own check: `$PD close calc-demo r-001 --owner accepted`.

Use `$PD status calc-demo r-001` at any point. See [docs/productdev.md](../../docs/productdev.md) and [docs/platforms.md](../../docs/platforms.md) (macOS only).
