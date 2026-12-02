---
name: productlab
description: >-
  Start and follow verified research runs with the ProductLab engine (Codex strategist, Claude
  researcher, independent Codex reviewer). Use when the user types /productlab, asks to discuss or
  start a ProductLab research run, to create a ProductLab project, or to know the status of a run.
  Not for quick lookups and not for writing software.
---

# ProductLab

All logic lives in the engine. The owner does not open terminals or copy prompts between agents: you
do. You discuss with the owner, fill in the briefing and run the commands on their behalf. Do not redo
the engine's work, do not judge the gates yourself, and never edit engine files, state, evidence or
verdicts.

Engine: `ENGINE="$PRODUCTSTUDIO_HOME"` (the root of the ProductStudio checkout; the owner exports it).
Command (`PL` below): `python3 "$ENGINE/ops/productlab.py"`.

Status of this component: the gates, schemas and budgets are covered by deterministic tests
(`tests/run_all.sh`). A real research run calls the `codex` and `claude` CLIs with the owner's
subscriptions, and it was only certified in the private installation this code comes from. In a fresh
copy `PL doctor` reports `certified: false` until the owner runs and approves their own acceptance run.

## 1. Check
Run `PL doctor`. If `certified` is `false` you may discuss and prepare the briefing, but do not start a
run: report `reason`. Acceptance consumes subscription quota and needs a separate, explicit approval
from the owner. Do not work around the block.

## 2. Discussion and project
Clarify the goal, the research question, the territory or scope, the constraints and when the result is
good enough. Ask only the questions that change the briefing. Then `PL list`.

- Existing project: `PL show <id>`.
- New project: write a JSON file in a temporary folder with `name`, `request` (the original request in
  the owner's words), `criteria` (1 to 8 verifiable sentences), `brief_text` (Markdown) and a
  proportionate `budget` (table below). Run `PL new <id> --spec <file>`, then `PL show <id>`. An
  existing profile is never overwritten.

Pick the budget from the request, never the maximum "to be safe". Values are ceilings, not targets.

| Size | web_calls_research / correction / hard_per_call / total | total_tokens |
|---|---|---|
| Simple: narrow question, few sources (default, `budget` may be omitted) | 12 / 6 / 20 / 30 | 1000000 |
| Medium: compare alternatives, one territory | 25 / 10 / 35 / 50 | 2000000 |
| Wide: several territories or international analysis (maximum) | 40 / 15 / 60 / 90 | 3000000 |

`model_calls` stays 8. A budget is fixed at creation: for a request of a different size, create a new
project.

## 3. Confirmation
Show briefly: request, criteria, scope, output, prohibitions (no paid API, spending, contact,
publication or development), models, budget (web calls, model calls, tokens), and that the run consumes
subscription quota with at most two automatic corrections. Ask for an explicit yes. Without a yes for
this exact briefing, do not start.

## 4. Start
Operational runs (`start`, `resume`) refuse to run unless the process was launched from an Orca terminal
(the `ORCA_TERMINAL_HANDLE` variable is set) and the `orca` CLI is installed. This is a hard dependency
of the current engine, not an option. A run can last tens of minutes, so use a visible Orca terminal
opened on the engine folder. Do not change the Codex account selected there and do not change models.

1. `orca terminal create --environment local --worktree "path:$ENGINE" --title "ProductLab <id>" --json`
2. `orca terminal send --environment local --terminal <handle> --enter --text 'python3 "$ENGINE/ops/productlab.py" start <id> --confirm <confirm_code>'`
3. Wait with a background command that ends when the terminal shows `"status":`, `BLOCKED:` or
   `IN PAUSA`. Do not relaunch while it is running.

If `show` returns a different `confirm_code`, the briefing changed: go back to confirmation.
Corrections and findings pass between agents automatically: do not intervene.

## 5. Outcome
Read with `PL status <id>` and open the indicated document. Report the state without embellishing it:

| State | What to say |
|---|---|
| `completed` | Accepted. `REPORT.md` |
| `completed_with_notes` | Accepted with non-blocking notes, list them |
| `delivered_not_approved` | **Not approved.** `DELIVERY.md`, reason and remaining findings |
| `stopped_uncertain` | **Not approved**, a call ended with an uncertain outcome. No resend |
| `rate_limited` | Paused. After the quota is restored: `PL resume <id> <run>` the same way |
| `active` | Interrupted: `resume` reuses the answers already received and never resends uncertain calls |

A `GO` from research is a proposal and does not authorize development. Give absolute links to the
documents. Do not start a second run to get a better verdict unless the owner asks.
