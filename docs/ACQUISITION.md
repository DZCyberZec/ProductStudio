# Research subsystem: acquisition, evidence, modules

Status: development. Certification is per installation: a fresh copy reports `certified: false` until the owner runs their own
acceptance. The current state is reported by `productlab.py doctor` (`pin_ok`, `certified`). Overall architecture:
`ops/ARCHITECTURE.md`.

## Components

| File | Task |
|---|---|
| `acquisition/parse.py` | HTML, JSON, CSV, PDF, text -> verifiable text |
| `acquisition/archive.py` | Append-only archive: original bytes, text, URL, date, hash, request |
| `acquisition/connectors.py`, `catalog.json` | Declarative data sources, pagination, deduplication, cache, coverage log |
| `acquisition/browser.py` | Limited, engine-driven AliasMode. **Off** (`ENABLED = False`): see Security |
| `acquisition/collect.py` | Method choice and resumable plan |
| `acquisition/excerpts.py` | Deterministic selection of what the models read |
| `acquisition/query.py` | Read-only querying of the archived evidence, with budget |
| `acquisition/strategy.py` | Query variants, unqueried sources, silences |
| `acquisition/limits.json` | Configurable limits; absolute maxima are in `limits.py` |
| `sources.py` | Safe network and citation verification (extended, not replaced) |
| `modules.py` | Runs each module as a run of the existing flow; `MODULES.md`, `SYNTHESIS.md` |
| `consult.py` | Strategic consulting: one targeted GPT opinion over the bridge, without research |
| `memory.py` | Derived view `memory-export/PROGETTI.md` from real projects and approved decisions |

`gates.py`, `bridge.py` and the ProductDev files are unchanged; `runner.py` only as declared below.

## Method choice

1. **API connector**, if one exists: `ted`, `boamp`, `usaspending`, `apple-search`, `apple-lookup`, `apple-reviews`.
2. **Direct HTTPS** for documents and static pages.
3. **AliasMode**: disabled. Pages that answer 200 but are JavaScript shells stay as static text, partial coverage with the gap
   declared. ANAC (`anac-bdncp`) is in the catalog as a **manual** source: acquisition records it as "not queried" with the
   address to consult by hand.
4. **WebSearch/WebFetch** remain with the researcher to discover sources not covered.

A refusal (403, 429, anti-bot page) never makes the method change: it becomes a gap.
Connectors are used in plans. The page of a new portal is added to the catalog as data; a portal with interactions other than
"search and read a table" requires code.

## Commands

```
productlab.py sources --tag procurement --territory IT   # databases before the plan
productlab.py new <id> --spec spec.json
productlab.py acquire <id>                                # acquisitions only: zero models, zero quota
productlab.py start <id> --confirm <code>                 # requires a certified engine
productlab.py resume <id> <run>                           # resumes only the pending activity
productlab.py extend <id> <run> --reason "..." --model-calls 1   # explicit, recorded budget extension
productlab.py consult <topic> --brief projects/<topic>/consult/inbox/brief.json   # targeted GPT opinion, no research
productlab.py consult <topic> --wait --brief <same file>        # waits for the engine state of THAT consultation
productlab.py consult <topic> --show                            # turns with identity and real state, no call
productlab.py memory                                      # derived view of real projects
```

Example module:

```json
{"id": "demand", "title": "Public demand", "criteria": ["C1"],
 "primary_sources": ["TED", "BOAMP"], "terms": ["maintenance", "CMMS"],
 "work": {"objective": "...", "steps": ["..."], "stop_conditions": ["..."]},
 "acquisitions": [
   {"id": "ted", "connector": "ted", "params": {"query": "FT~\"CMMS\" AND publication-date>=20260101"}},
   {"id": "rules", "url": "https://example.org/regulation.pdf"}],
 "budget": {"total_tokens": 400000}}
```

Each criterion belongs to exactly one module. `web_calls_total` and `total_tokens` are divided among the modules; `gpt_calls`
and `model_calls` are **global** caps of the run (see below).
Each module has its own run, state, evidence and at most two corrections (`<run>.<module>`).
An error or refusal stays inside the module. Quota exhausted and integrity violated stop everything.
A briefing changed after start blocks the resume. The overall outcome is approved only if all modules are (`MODULES.md`).

## Queryable evidence, citations, progressive research

- **Read-only querying** (`query.py`). The researcher may return a provisional output with `evidence_requests` (`find` by
  words, `item` for a record, `section` for a range of a document; at most 12). The engine answers **once per version**, only
  from the archive of that research unit, with budget `query_calls` 30 and `query_chars` 150,000 (`limits.json`) and at most
  12,000 characters per answer. Each answer declares the cut before/after and `next_start`. Requests are validated
  (hexadecimal identifiers, no path, no shell); a repeated one is answered from the log at no cost; the budget is computed
  from the log on disk and does not reset on restart. The researcher's second call uses the run's call and token budget like
  any other.
- **Reviewer: no direct querying.** `review-role.json` is fixed by the ProductDev pin and cannot be extended without
  invalidating it. For each citation the reviewer receives the whole record (or windows around the citation, with the omitted
  parts declared) and the `evidence_id` of every source. What the researcher read through `evidence_requests` enters the cited
  sources, hence also the reviewer's pages.
- **Citations bound to the record.** Each source may carry `evidence_id`. If several records share the URL the id is
  **mandatory**; the citation must be in that record, otherwise the source is rejected (no fallback to the web). An id that
  does not exist or belongs to another URL is rejected. Verified evidence keeps `evidence_id`.
- **Progressive research.** `productlab.py sources` lists the databases of the sector; an acquisition may have up to 6
  `variants` (another language, other terminology) besides the broad query and `filter_terms` (local filter). The log says how
  many new records each variant yielded. If a query retains nothing, the log reports the silence and the unqueried sector
  sources; the prompt reminds that zero results does not prove absence of a market.
- **Budget and truncation.** Acquisition requests, bytes and records are derived from the archive: a restart resumes from what
  was already spent (cached answers do not count). A PDF beyond `pdf_pages` is cut and the cut is declared (coverage gap and
  `truncated` in the record's provenance); texts beyond the limit are rejected, not cut.

## Claude/GPT collaboration, quota and reuse

- **Essential evidence.** Long structured records always keep the connector's `essential` fields (`catalog.json`: identifier,
  title, publisher, rating...) even when the description is shortened by `excerpts.shorten`. No per-project logic.
- **Reviewer packet** (schema fixed by the unchanged pin): `deterministic_checks_passed` (checks already passed by the code),
  `researcher_evidence_queries` (log of the researcher's queries, built by the engine from its own log, with the retrieved ids
  that were not shown at the start) and, for corrections, `previous_review` and `documents_diff`.
- **Automatic citations.** `research.bind_citations` binds the citation to `evidence_id` when the text is in exactly one of the
  records that share the URL. If it is ambiguous or absent nothing is invented: the gate asks for a correction. The `auto_bound`
  summary is in `source-report.json`.
- **GPT's role.** Only initial strategy (if the profile carries no plan), independent review of milestones and substantive
  disagreements. Never for formal checks, parsing, identifiers, grammar or intermediate steps. Cap per run/module:
  `budget.gpt_calls` (default 4, 0 allowed only with `verification: "none"` and a `work` plan), besides `model_calls`
  (minimum 2) and tokens. Each call records `reason` and `contribution` (section "GPT calls: reason and contribution" of
  REPORT/DELIVERY). Findings are consolidated into a single review.
- **Global budget.** `gpt_calls` and `model_calls` of the profile hold for the whole modular run. When a module starts, its cap
  is `min(own cap, total + extensions - consumed by the others - reserve of the modules not yet started)`, computed from the
  state on disk (resume recomputes, never counts twice). The reserve per module is 1 GPT call and 2 model calls (execution +
  review), 0 and 1 with `verification: "none"`. An execution, even a correction, does not start if it would leave no room for
  the mandatory review: it stops with `budget_exhausted` without wasting the call. Interrupted or uncertain calls count as
  consumed and are recorded with `measured: false` (token consumption not available), distinct from measured consumption. No
  automatic increase.
- **Mode without GPT.** `verification: "none"` (quick research) with `gpt_calls: 0` and `work` (agreed plan, even without
  modules): Claude only, no Codex login required, outcome `delivered_unreviewed` ("UNREVIEWED INFORMATIONAL", never approved).
  The default remains `verification: independent`, which cannot be approved by Claude. `studio/policy.json`
  (`require_independent_review`) is unchanged.
- **Distinct causes.** Each non-approved outcome has `kind`: `provider_quota` (`rate_limited`), `internal_budget`
  (`budget_exhausted`), `malformed_output`, `uncertain_outcome` (`stopped_uncertain`), `quality_rejection`,
  `security_violation` (unexpected tool event or non-independent review: `stopped_uncertain`, no retry), `not_reviewed`.
- **Internal budget exhausted.** The work already done (research, evidence, verdicts) is kept. The owner may record an
  extension (`productlab.py extend`, in `projects/<p>/runs/<run>/budget-extensions.json`, append-only) and then `resume`: it
  continues only the pending activity, without changing the approved briefing, deleting verdicts or repeating acquisitions. A
  review that is already valid is not repeated if evidence and dependencies do not change.
- **Final synthesis.** With `synthesis: true`, `modules.report` writes `SYNTHESIS.md`, the code-generated basis that orders the
  modules into verified, informational unreviewed, gaps and not approved. It calls no models; the synthesis across modules is
  written by Claude in chat from that basis, without an extra GPT call.
- **Strategic consulting** (`ops/consult.py`). A targeted GPT opinion without research, over the existing bridge and receipts.
  State in `projects/<topic>/consult/consult.json`: context (up to 12000 characters), decisions approved by the owner, turns.
  The packet of each turn contains, when relevant: approved decisions, context (goal, skills, resources, constraints, state),
  alternatives already considered, Claude's preliminary reasoning, open uncertainties and disagreements, question and reason,
  confined attachments (30000 characters at most). Never the turn history. The turn's context is saved **before** the call and
  therefore reaches it. Texts that look like credentials are rejected. Cap `gpt_calls` per topic (3), a cap and not a target.
  The opinion is declared unverified and does not inherit the memory of the ChatGPT chat.
  - **Identity.** Each turn has `id` and `key` (hash of the request and of all inputs; the reason does not count). An identical
    request already completed returns the saved answer without calling or consuming quota; a deliberately new consultation is
    requested with `--again`.
  - **One submission at a time.** `flock` per topic (same idiom as run state, `ops/runtime/.locks/`): a second start answers
    `in_progress` without touching the state.
  - **Alive or interrupted.** A `submitted` turn has time, timeout and child pid in the receipt. Before every new submission,
    and at every `--show` or `--wait` with the lock free, the engine resolves it: receipt completed = answer recovered without
    resend (`recovered`); child alive = `in_progress`; no receipt = never sent (`not_sent`, consumes nothing); child absent and
    receipt not completed = `stopped_uncertain` with `evidence`. Elapsed time, an ANSWER.md still absent or a truncated process
    list never prove interruption. No automatic retry.
  - **Waiting.** `--wait` reads only the engine state for that identity (not the terminal scrollback), up to `--max-seconds`
    (330): when time runs out it answers `in_progress`, which is not an error.
  - **Quota.** A `pending` turn with no polling: the same brief does not retry by itself; `--retry-quota` is needed, at the
    owner's request. Different inputs replace the suspended request (`superseded`, nothing consumed).
  - **Paths.** `--brief`, `--question-file`, `--context-file` and `--attach` are relative to the engine root
    (`$PRODUCTSTUDIO_HOME`) and confined by `gates.confined`, which has not been weakened; credential files are rejected.
  - **Terminal.** Created in the project's workspace (`orca terminal create --worktree path:$PWD --command ...`): the engine is
    not a worktree registered in Orca and does not need to be.
- **GPT quota exhausted.** The module with a pending review becomes `awaiting_review` (or `awaiting_strategy`) and the work is
  kept. The other modules with an agreed plan continue research without calling GPT. Overall state `awaiting_review`;
  `MODULES.md` declares the preliminary results **NOT REVIEWED**. No approval without independent review, no periodic quota
  check. `resume` resumes only the pending reviews, without repeating research. If Claude quota runs out everything stops, as
  before. The provisional plan of a module without `work` is not prepared by the engine (it would require a non-binding
  strategy call): Claude prepares it in chat, declared non-binding, and the owner must approve it.
- **Evidence reuse.** A module may have `evidence_from: <previous run of the same project>`: archive and plan are copied after
  an integrity check, with no new acquisition.

## Security

- Public HTTPS, verified and pinned IP, no proxy, every redirect rechecked.
- POST only to the catalog's fixed addresses, without redirects.
- PDFs extracted with `pdftotext` in a separate process, with a maximum time.
- Limits per format: HTML and text 4 MiB, JSON 8, CSV 16, PDF 20; 150 MiB and 300 requests per research unit (counters restart
  after a restart; cached answers do not count).
- Acquired content is sent to the models only as untrusted data.
- Browser: **disabled** (`browser.ENABLED = False`; `Browser.__enter__` refuses without starting any process). The code (9 MCP
  tools out of 53, engine-only scripts, environment without keys, profile without proxy) remains but is unreachable until
  confinement is demonstrated. No global Claude, Codex or Orca configuration is modified.

### Why the browser is off

A page loaded in the research browser could reach services on the local machine and on private networks. Checking the final URL
is not enough: subresources and requests made by the page do not go through the engine, and the browser tool that would allow
intercepting them is not available on the browser used. Without effective confinement (a system-level network filter, or working
interception) the browser stays off. Re-enabling it requires changing the constant **and** demonstrating the confinement with a
test.

### Browser backend notes

- The browser is driven by a third-party desktop application that simulates a browser fingerprint; from the engine's configuration
  there is no way to disable that simulation. Some public statistics sites reject the plain HTTP client and accept this browser.
  **Owner decision: such sites are not acquired automatically.** They stay in the catalog as manual sources.
- The engine does not create or modify browser profiles, and visits only authorized domains. It discards the content if the final
  address is not authorized, but **does not prevent the request** made by a hostile authorized page, nor does it filter
  subresources.

## Benchmark

A zero-model-call benchmark was run on the private installation this subsystem comes from. Its data are not published and are not
reproducible from this repository. What it showed, in general terms: formats the previous engine refused (JSON lookups, review
feeds, large pages) can now be read; public procurement and statistics queries return the expected records when the query is
broad enough, and can miss them when the wording is too narrow; the text sent to the reviewer is about two thirds smaller for the
same archived pages, with the citations still present.

The comparison queries were written knowing the outcomes to be found: the benchmark proves **technical retrieval**, not that a
researcher will formulate the same queries unaided. It does not prove the quality of the analysis built on top.

During development a review feed answered empty in some launches and complete in others. An empty answer without a total is
therefore recorded as a gap, never as "complete".

## Remaining limits

0. **Reviewer without direct queries** (schema fixed by the ProductDev pin). The researcher has a single round of queries per
   version, at the cost of one extra call. The reviewer receives the researcher's query log but cannot query directly.

1. **The model sees only part of the records** and cannot ask for more. Full counts are in the query summary. Analyses over the
   whole set need narrower filters, more modules or deterministic aggregations, not yet present.
2. The reviewer does not see a whole page beyond 30,000 characters: it receives windows around the citations. A contradiction
   far away may escape. The limit is configurable.
3. Selection is based on words (`terms`), not on meaning.
4. The quality of AI analysis with the new flow is not proven: the module tests use simulated models. The quality of analysis
   with real models is not guaranteed by technical acceptance.
5. The check proves the citation is in an element acquired from that URL. If several records share the URL (ANAC), a very short
   citation may attach to the wrong record.
6. ANAC depends on the structure of the dashboard: only the "Oggetto bando" (tender subject) field, search by words, shows at
   most 250 rows, about 75 s per query. If it changes, the outcome is a logged error.
7. TED: above threshold only. USAspending: federal awards only; grants separate. There are no connectors for SAM.gov, MePA or
   German portals. Apple: at most 10 pages of reviews.
8. No OCR for scanned PDFs, Excel, XML or content behind login. The OSHA page that answered 403 stays excluded by choice.
9. A failed acquisition stays failed in that run: resume does not retry it.
10. A module in technical error is resumed with `resume`; a module cannot be started alone.
11. **Review grouped across modules is not implemented.** Each module has its own consolidated review: the receipt validation
    (`gates.validate_review`, fixed by the pin shared with ProductDev) binds the review to a single author and to that
    module's evidence. A single review across several modules would require changing that gate. Savings come from agreed
    plans, reuse of valid reviews and budget reserve.
12. **The engine does not write the synthesis across modules**: it provides the basis (`SYNTHESIS.md`); conclusions across
    modules are Claude's and stay unreviewed if the modules are.
13. **Quality with real models not proven** for the new modes (quick, consulting, extension): the tests use the simulated CLI.
    The first real use should be a new project chosen by the owner.

## To certify an installation

Certification is per installation: a fresh copy reports `certified: false` until the owner runs their own acceptance.

1. Check that ProductDev, if present, is integrated without conflicts and that its test that the ProductLab code is untouched
   passes against the engine manifest of this installation (that test compares the engine with the previously certified pin, so
   it fails until the manifest is updated).
2. Set the new pin in `ops/installation.json`. The new files (`acquisition/`, `modules.py`, `test_acquisition.py`) are fixed by
   `ACQUISITION_LOCK` in `sources.py`, already in the pin: `gates.py` stays identical and the ProductDev pin stays valid. Any
   change to those files requires updating the fingerprints.
3. **A complete new acceptance run** (consumes quota): frozen files have changed, old proofs cannot be imported.
4. One small operational proof with 2 modules and evidence acquired by the engine: about 4 calls. It is needed because the flow
   with real models has never been run otherwise.
5. Merge and a new `doctor`. The updated skill (sources, modules, preview, absolute path in the start command) becomes active
   only then.

## Resumable acceptance per single proof (`certification.py`)

Introduced after acceptance attempts that stalled (Codex stall, 300 s) or in which the reviewer rejected a paraphrase of a
"no contact" constraint.

- **Proof ledger** `ops/evidence/proof-ledger.json`: append-only, each entry is chained to the hash of the previous one. A
  verdict is neither modified nor deleted.
- **Dependency fingerprint** per proof (runner code, bridge, gates, schemas, instructions, studio rules, brief): a PASS is
  reused, without calls, only if the fingerprints are equal. If a file a proof depends on changes, only that proof is repeated.
- **Classification**: timeout or rate limit = `INTERRUPTED` (technical interruption, no verdict, resumed up to 2 times); gate or
  reviewer rejecting = `FAIL`, with a deterministic literal check of the required phrasings ("exact", "qualified", "missing").
- **A FAIL stays.** The same proof on identical dependencies is not rerun without `certification.py authorize <proof> <reason>`.
  A PASS and a FAIL on the same dependencies are not chosen between at will: the block prevails.
- Deterministic proofs (tests, sandbox) are always repeated, at no model cost.
- Tests: `test_certification.py`, with recorded receipts of the two interrupted attempts (`ops/test_data/certification`).
