Status: ProductLab 0.3.0 development; level-L of ProductDev is experimental;
no professional-quality validation yet (technical tests only).

# ProductLab: architecture

A generic strategic advisor and research engine, usable from any project in Orca. No sector, project or priority is written
into the operational code: `project-alpha` and `project-beta` stand for historical acceptance fixtures (`runner.packet`,
`runner.export_memory`, `certification.py`, `check_install.py`, `policy.json:project_order`), isolated and ignored by
research. Universal rules live in `AGENTS.md`; the rules of individual projects live only in `studio/DECISIONS.md` and in
their profiles.

## Documents and levels
| Level | Content | File |
|---|---|---|
| 1. Universal engine rules | safety, evidence, review, corrections, quota, budget, precedence of decisions | `AGENTS.md` (`CLAUDE.md` imports it) |
| 2. Owner profile and preferences | goals, tools, preferences, human-intervention principle; the personal profile lives in the owner's notes folder (pointer only) | `studio/OWNER.md` |
| 3. Binding architectural decisions | decisions valid for every project | `studio/DECISIONS.md`, section `## Decisioni architetturali`; method and process in `studio/STRATEGY.md`, `studio/WORKFLOW.md`, `studio/policy.json` |
| 4. Single-project decisions | valid only within the stated scope | `studio/DECISIONS.md`, section `## Decisioni di singoli progetti`; `projects/<id>/` |
| 5. Historical decisions no longer binding | original text verbatim | `studio/DECISIONS.md`, section "History"; "Historical pilot" in `studio/WORKFLOW.md` |
| 6. Acceptance fixtures | synthetic test cases, not rules | `studio/ACCEPTANCE.md`, `studio/BENCHMARK.md`, `ops/fixtures/` |

`policy.json:project_order` keeps this name (it is used only to be excluded by `research.py` and `measure_prompts.py`, which
are not modified here): it is a fixture key, not a priority. `runner.packet` (the legacy fixture path) reads the line
`- ProjectAlpha è il primo candidato` from the History section of `DECISIONS.md`. `runner.export_memory` splits the file at
the string `## Proposte operative`, now present as `### Proposte operative` in the History section: the cut is still valid
and is needed only by the legacy path. The operational export (`memory.py`) instead includes only the sections `## Decisioni architetturali`
and `## Decisioni di singoli progetti`, never history or proposals.

## Which documents are loaded automatically
- A Claude session in another Orca project or worktree loads only THAT project's `CLAUDE.md`/`AGENTS.md`, not the engine's.
  The engine rules reach it only through the skill.
- The engine documents are loaded automatically only if the working session is inside the engine. The CLIs launched by the
  bridge do **not** read them: `bridge.command` passes Codex `project_doc_max_bytes=0` (no `AGENTS.md`) and Claude
  `--setting-sources ''` (no project `CLAUDE.md`: this second point follows from how the CLI works and is not proven with a
  call). GPT receives only `ops/agent-instructions.md` and the request packet.
- `AGENTS.md` stays short and universal: it is read by Claude sessions opened inside the engine.
- Correction: an earlier version of this section said the bridge CLIs read `AGENTS.md`. That was wrong for Codex, as the
  command shows.

## Modes (chosen by the skill from the request, `skills/productlab/SKILL.md`)
| Mode | Engine | GPT |
|---|---|---|
| Discussion | none: chat with Claude | 0 |
| Strategic consulting | `productlab.py consult` -> `consult.py` | 1 per turn, cap proportionate and chosen with the owner (3 only if `--gpt-calls` is omitted), opinion unverified |
| Quick research | profile `verification: "none"`, `gpt_calls: 0`, `work` -> `research.run` (requires `certified: true`, like every run) | 0, outcome `delivered_unreviewed` |
| Deep research | `research.run` / `modules.run`: strategy or plan, acquisition, research, independent review | 2-5 |
| Audit | Claude analysis; optional `consult --attach` | 0-1 |
| Resume | `list`, `status`, `consult --show`, `resume`, `extend`, `memory` | 0 until restarted |

## Roles and flow of a research run
Strategist (Codex/GPT), researcher (Claude), independent reviewer (Codex/GPT). The gate in code (`gates.py`, `runner.py`)
decides acceptance; Claude does not approve its own work. Commands (`ops/productlab.py`): `doctor`, `list`, `new --spec`,
`show`, `sources`, `acquire`, `start --confirm`, `resume`, `status`, `extend`, `consult`, `memory`.
1. `new`: profile (request, criteria, brief, budget, optional `work`, `verification`, `synthesis`, modules). `show` gives the
   `confirm_code`; `start` requires it.
2. Strategy (GPT), skipped if there is an agreed plan (`work`, per module or per project).
3. Acquisition without models (catalog API connectors, URLs), hashed archive, web budget, declared truncations.
   AliasMode browser off.
4. Research (Claude) on the evidence shown; one round of read-only `evidence_requests`; citations bound to `evidence_id`.
5. Deterministic checks in code: never delegated to models.
6. Review (GPT) with the query log and the already-passed checks in the packet; at most 2 corrections; targeted re-read
   during correction. Omitted only with `verification: "none"`: the outcome is never "approved".
7. Modules: separate runs `<run>.<module>`, `MODULES.md`, `SYNTHESIS.md` (basis for the synthesis, no models, if requested).

## Model calls and budget
- Subscription CLIs only, through `bridge.py`: receipts on disk, no resend of uncertain outcomes, tools disabled, no paid API.
  A run without GPT (`gpt_calls: 0`) requires only the Claude login (`productlab.auth`).
- `gpt_calls` (strategy + review) and `model_calls` are **global** caps of the run even with several modules: a module's cap is
  the remainder (total + extensions - consumed by the others - reserve of the modules not yet started). Reserve per module:
  1 GPT and 2 model (1 with `verification: "none"`). An execution does not start if it leaves no room for the mandatory review.
- Interrupted or uncertain calls count as consumed (`measured: false`, token consumption not available).
- Every GPT call records `reason` and `contribution`. No automatic budget increase.
- Extension: `extend` appends a record to `projects/<p>/runs/<run>/budget-extensions.json`; `resume` continues only the
  pending activity (briefing, evidence and verdicts unchanged, nothing repeated).

## Causes of a non-approved outcome (`kind`)
`provider_quota` (`rate_limited`), `internal_budget` (`budget_exhausted`), `malformed_output`, `uncertain_outcome` and
`security_violation` (both `stopped_uncertain`, no retry), `quality_rejection` (`delivered_not_approved`),
`not_reviewed` (`delivered_unreviewed`).

## Quota
Rate limit -> `RateLimitError`, checkpoint, no polling and no automatic switch of account or model. GPT quota exhausted: the
module with a pending review moves to `awaiting_review` (results NOT REVIEWED), the others with an agreed plan continue
without Codex, `resume` resumes only the pending reviews. Claude quota exhausted: everything stops.

## Strategic consulting
`consult.py`: state in `projects/<topic>/consult/consult.json` (short context, decisions approved by the owner, turns).
Each turn sends instruction, decisions, context, question and confined attachments (30000 characters), never the history.
The opinion is declared unverified and does not inherit the memory of the ChatGPT chat. It reuses `runner.call`/`bridge`; it is
not an orchestrator.

## Certification (`certification.py`, `check_install.py`)
Certification is per installation. A fresh copy of the engine reports `certified: false` until the owner runs their own
acceptance on that installation; no certificate travels with the code.

Hash-chained ledger (`ops/evidence/proof-ledger.json`) verified against Git. Each proof carries the fingerprint of its
dependencies (`DEPENDS`: `runner.py`, `bridge.py`, `gates.py`, `studio/*`, the fixtures' BRIEF, role schemas, ...). A PASS is
reused if the fingerprints do not change; `reaffirm` carries a PASS over to today's dependencies (a COMPATIBLE entry, with the
recorded base for every changed file) only if every changed dependency is shown to be irrelevant to that proof: data that no
proof executes (the `ACQUISITION_LOCK` table), a consumed document whose part that reaches the models is identical
(`CONSUMED`: for the three fixture proofs the excerpt of `DECISIONS.md` read by `runner.packet`; for `strategy-benchmark` the
case and rubric of `BENCHMARK.md`), a descriptive document that no model of the proof receives (`DESCRIPTIVE`: `OWNER`,
`WORKFLOW`, `ACCEPTANCE`, `BENCHMARK`, and `DECISIONS` for the proofs that do not consume it), a project document that no CLI
of the proof loads (`IMPLICIT`: `AGENTS.md`, `CLAUDE.md`; true for Codex with `project_doc_max_bytes=0`, not for Claude). Every
other dependency (including `studio/STRATEGY.md`, `studio/policy.json`, the code and the role schemas) is exact: if it changes,
the proof is invalid again, and only that proof.
Changes to `research.py`, `modules.py`, `profiles.py`, `productlab.py`, profile schemas, the skill and the new modules are not
dependencies of the proofs that use models: they change the engine pin, they do not invalidate the proofs.

## Owner context and strategic behavior
The operational engine (consulting, research) does not read the owner's notes folder: no module opens the profile or index
notes. Only the acceptance run (`check_install.py`) reads the index note and the project note, read-only, to record their hash.
Context retrieval, mode choice, when to involve GPT and the privacy check of the brief are coordinator behavior, prescribed by
`skills/productlab/SKILL.md` (sections "Method and autonomy", "Context and rules", "Rigor", 1b). The code guarantees only what
is deterministic: brief keys and caps, credential filter (not a privacy check), identity, locks, receipts, call cap.
`memory-export/` is a legacy view (no longer generated by `memory`, which writes `PROGETTI.md` and `progetti/<id>.md`): it is
not normative. Reusable acceptance scenarios: `ops/acceptance_scenarios.json` (`ops/test_scenarios.py` checks only the
documentary part; a model's behavior remains to be verified live).

## Specialist methods (`skills/productlab/methods/`)
Four craft documents (`strategy`, `market-intelligence`, `marketing-sales`, `finance`) with formulas, techniques,
interpretation criteria, sources and typical errors. `SKILL.md` indexes them by keyword and has them read only when the
question requires it; they are not checklists and do not create agents. GPT takes on specialist roles from the first line of
the `question`, with no change to the consulting contract. Informational web searches are authorized per topic, distinct from
structured research and without bypassing its gates. **Outside the pin (provisional):** they are not in
`gates.CANONICAL_FILES` nor in `ACQUISITION_LOCK`, so `doctor` does not see a change to them; the version hashes are recorded
in `ops/REVISIONE_COMPETENZE.md` as a comparison, not as protection verified by the engine.
`skills/productlab/SKILL.md`, instead, is pinned: until `ops/installation.json` is realigned, `pin_ok` is false and consulting
is blocked too; the repin is a mandatory step before installation.

## Remaining limits
See `ops/ACQUISITION.md` (Remaining limits, items 0-13). In particular: no review grouped across modules (the
`validate_review` gate is fixed by the pin shared with ProductDev), quality with real models not proven for the new modes,
compatibility with ProductDev not verified (`ops/SHARED_WITH_PRODUCTDEV.md`).

Note: the engine matches these governance headings and lines **literally, in Italian** (they are written by the owner in `studio/DECISIONS.md`). Translating them breaks the lookup silently; a future version may accept both languages.

## Integrity and pins

| Control | Covers | Fails when |
|---|---|---|
| ProductLab pin (`ops/installation.json`, checked against the git commit) | engine code, tests, skill, schemas | a listed file differs from the pinned commit: no run, no consultation |
| `ACQUISITION_LOCK` (`ops/sources.py`) | acquisition subsystem, consult, memory, modules, the integrity module and data, scenario files and their tests | `doctor` reports the pin as not verified |
| ProductDev pin (`dev/pin.json`) | the shared core files, `dev/`, the ProductDev skill | ProductDev refuses to run |
| `ops/integrity.json` (informational, `doctor` field `integrity`) | the four methodology files; the shared core and `review_accepts` as they were when the components were joined | reported only, never blocks |

`python3 scripts/regen_pins.py --check` lists stale derived hashes; without `--check` it rewrites them (lock, pin manifest, ProductDev pin,
methods). It is bookkeeping, not certification: it runs no test and writes no evidence. Without `--accept-core-change` the script refuses to rewrite anything when a shared core file or `review_accepts` differs from `ops/integrity.json`, so
that ProductDev is never affected by accident. `tests/test_pins_current.py` fails when a hash is stale.
