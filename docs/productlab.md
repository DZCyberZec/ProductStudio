# ProductLab (alpha)

> **Release limitation.** In this public release the ProductLab research runner (`start` and `resume`) cannot be started from a fresh checkout: it expects the governance files and the acceptance evidence of the private installation it was extracted from, and an Orca terminal, and there is no public re-certification procedure yet. `doctor`, `list`, `new`, `show` and `status` work, and the core it shares with ProductDev (CLI adapter, gates, source checks, profiles) is covered by the deterministic tests.

ProductLab runs verified market and strategy research. It is **not** a tool for writing software and it is not for quick lookups: a run takes tens of minutes and consumes subscription quota.

## Strategic consulting (the usual way to use it)

Most of the time ProductLab is a conversation, not a pipeline. The skill (`skills/productlab/SKILL.md`) sets the identity, the standards of a good contribution, how the owner's notes may be used, when web research and GPT are allowed, and what needs an explicit yes. Craft notes are read when relevant: `methods/strategy.md`, `market-intelligence.md`, `marketing-sales.md`, `finance.md`, `channels.md`, `customer-behavior.md`. Procedures for the engine (a GPT consultation, status, structured research, resuming) are in `skills/productlab/operations.md`, read only when the engine is used.

- **Memory is optional and bounded.** A new exploration needs no notes; at most the owner's profile when skills and resources matter. Earlier shortlists, evaluations and conclusions are read only when the owner asks for continuity or there is a stated concrete reason.
- **GPT is a colleague, not a step.** No mandatory call; a ceiling is proposed at the first consultation and needs the owner's yes. Consultations go through the engine, with receipts and a call budget, on the owner's subscription.
- **Research** done inside the conversation is informational and authorized per topic; the structured pipeline below is separate, needs certification and is never imitated.
- **What is not shown.** Offline tests check the documents, the wiring and the engine's gates, not the quality of the advice. See [evaluation/FINDINGS-run2.md](evaluation/FINDINGS-run2.md) for what was observed and its limits.

## Structured research pipeline

1. **Briefing.** You and Claude agree the request, 1 to 8 verifiable criteria, the scope and a budget. `productlab.py new <id> --spec briefing.json` writes an isolated project (`projects/<id>/profile.json` and `BRIEF.md`). A project is never overwritten; a different size of request means a new project.
2. **Confirmation.** `productlab.py show <id>` prints the briefing and a `confirm_code` derived from the project files. Starting requires that code, so a briefing that changed after your approval cannot start.
3. **Strategy** (Codex). Turns the briefing into operational work. The original request and criteria are grafted in by the runner, never re-typed by the model.
4. **Research** (Claude, read-only `WebSearch` and `WebFetch`). Every source must be a page opened with `WebFetch` and must carry a quotation.
5. **Source check** (script). For each source the runner makes an independent HTTPS GET, finds the quotation in the visible text and archives body, text, timestamp and hash. It rejects private hosts, mixed DNS, credentials in URLs, non-public redirects, non-text responses, errors and oversized bodies. This proves a page was reachable and contains the text. It does not prove the claim is true.
6. **Independent review** (Codex). Receives the original brief, criteria and the complete verified pages in a separate data block. Assesses every criterion and cites the artifact.
7. **Gate.** Deterministic. A recommendation of ACCEPT is not a PASS: the gate checks schema, completeness of the criteria, checkable citations, distinct identities, manifest and limits.

## Outcomes

| Status | Meaning |
|---|---|
| `completed` | Accepted. `REPORT.md` |
| `completed_with_notes` | Accepted with only low-severity, non-blocking findings, listed in the report |
| `delivered_not_approved` | Not approved. `DELIVERY.md` states the reason and the open findings |
| `stopped_uncertain` | Not approved: the outcome of a call was uncertain. No automatic resend |
| `rate_limited` | Paused on a usage limit. `resume` continues later |

Exit codes of `start` and `resume`: 0 accepted, 2 not approved or uncertain, 3 paused for quota, 1 blocked.

## Corrections and retries

At most two automatic corrections of a result. Rejected sources produce structured feedback (URL, error, reason, required correction) that is passed to the corrective attempt; the same prompt is never repeated. Review findings can reopen the research within the correction limit. After a verified timeout one new attempt per role is allowed. A review that was already rejected is not repeated on the same input.

## Commands

All commands are run by the skill on your behalf. `PL` below is `python3 ops/productlab.py`.

| Command | Effect |
|---|---|
| `PL doctor` | Whether this engine is certified and may start runs. Read-only |
| `PL list` / `PL status [id]` | Projects and runs. Read-only |
| `PL new <id> --spec briefing.json` | Create an isolated project |
| `PL show <id>` | Briefing, budget, models, `confirm_code` |
| `PL start <id> --confirm CODE [--run-id ID]` | Authorized run. Must be launched from an Orca terminal |
| `PL resume <id> <run>` | Continue after a quota pause or an interruption. Does not resend uncertain calls |

`ops/runner.py selftest` runs the engine tests without calling any model. The other `runner.py` actions are installation fixtures that consume quota.

## Requirements and honest caveats

- `start` refuses to run unless `doctor` reports `certified: true` for the exact files in the pin. After any change to a pinned file, the engine must be re-certified; that check consumes quota and needs the owner's authorization. See [configuration.md](configuration.md).
- The engine requires a Claude login of the `claude.ai` kind with the `max_5x` plan tier, and a Codex login "using ChatGPT". Paid API keys are removed from the environment of every child process. See [supported-models.md](supported-models.md).
- Starting requires an Orca terminal (`ORCA_TERMINAL_HANDLE`).
- Sources are limited to HTML and plain text: JSON open-data APIs are rejected, and some sites answer 403 to the check.
- The reviewer's commercial-claims control is worded for commercial research and was not generalized.
- Budgets are ceilings. Quota is checked by hand, not by the runner (there is no quota preflight).
- Maturity: alpha. See [limitations.md](limitations.md).

## Budget sizes

The skill chooses a size from the request. Values are ceilings, never targets.

| Size | web_calls_research / correction / hard_per_call / total | total_tokens |
|---|---|---|
| Simple (default) | 12 / 6 / 20 / 30 | 1,000,000 |
| Medium | 25 / 10 / 35 / 50 | 2,000,000 |
| Wide (maximum) | 40 / 15 / 60 / 90 | 3,000,000 |

`model_calls` stays at 8. Exceeding the hard web-call limit stops the process and the work of that call is lost.
