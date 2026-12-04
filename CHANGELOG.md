# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). The project is pre-1.0: interfaces can change between minor versions. Versions follow [Semantic Versioning](https://semver.org/) with that caveat.

## [0.3.0-alpha.1] - unreleased

Technical consolidation of ProductLab and ProductDev plus the ProductLab strategic-consultant skill. Alpha; not professionally validated; structured research not certified.

### Changed (ProductLab essential skill, candidate cf44df9)
- `SKILL.md` reduced to identity, standards, memory, GPT, research and authorizations; engine procedures moved to `skills/productlab/operations.md`; new bounded memory rule; installer writes a scoped `CLAUDE.md` in the test workspace.
- Observations and their limits: `docs/evaluation/FINDINGS-run2.md` (not a certification).

### Added (F2, ProductLab import)
- ProductLab engine subsystems: strategic consultations (`consult`), project memory, operational modules, the acquisition subsystem (`ops/acquisition/`), per-installation certification (`certification.py`) and their deterministic tests.
- Strategic skill with four methodology documents (`skills/productlab/methods/`: strategy, market-intelligence, marketing-sales, finance), in English.
- Acceptance scenarios (documentary checks only; live behaviour is not verified) and engine documents (`docs/ARCHITECTURE-engine.md`, `docs/ACQUISITION.md`).
- Synthetic test fixtures replace the private captured data.

### Added (F3, core reconciliation)
- `ops/integrity.py` and `scripts/regen_pins.py`: a report on the four methodology files and the shared core (`doctor` field `integrity`), and one command that regenerates every derived hash in the right order. Bookkeeping, not certification.
- ProductDev pin regenerated for the single shared-core change (`ops/runner.py`, fixture functions only); `review_accepts` and the other five core files are unchanged.

### Added (F4, portability check)
- `tests/test_clean_install.py`: install, status and uninstall from a temporary copy with a scrubbed environment.

### Changed (F5, quality revision of the ProductLab skill)
- One priority order (safety and authorizations, owner's decisions, professional quality, presentation preferences); presentation never reduces depth.
- Adaptive research (decisive unknowns, pages read, decisive figures verified by the main model, URL/date/provenance/limits), delegation by task difficulty, GPT as a colleague in any phase, memory chosen by the question, optional dossier.
- Methods: worked examples and techniques (different options, incomplete data, demand, segmentation, reviews, funnel, channels, pricing, margins, sensitivity).

### Added (F6, offline preparation of the evaluation)
- `scripts/transcript_metrics.py` (descriptive, no score), `docs/evaluation/` (rubric, three reference briefs, a live plan with budget). **Nothing was run live.**

### Known limits
- Technical tests only. No professional-quality validation, no certification of the combined tree (`certified` is false by design).

## [0.2.0-experimental.1] - 2026-12-02 (pre-release, `experimental` branch)

Experimental Preview. **The live test of level L was not passed. There is no certification. Do not use on real products.** Full account: `docs/experimental-level-l.md` on the `experimental` branch.

### Added
- ProductDev level L: a product plan with several increments, dependencies, one owner approval of the mandate, and `PD product` commands (`new`, `approve`, `adopt`, `advance`, `revise`, `resolve`, `integrate`, `deliver`, `close`, `worker`, `status`).
- Disjoint file ownership per increment (`owns`, `contract`) and concurrent workers through a `claude-cli` backend (up to 4, default 2), with a declared `sequential` fallback; serialized integration with replay of commits.
- Quality profiles FAST, BALANCED (default) and STRICT, with risk classification from the real diff, technical-debt triage and differential re-review.
- Provisional integration while GPT quota is exhausted, budgets (calls, tokens, workers, wall time), `PD report`, `PD probe`, worktree lifecycle commands (`worktree`, `worktrees`, `paths`, `deliver`), review packet de-duplication and per-call-type timeouts, and a session ceiling on GPT calls (`PD_CALL_CEILING`).
- Documentation and a synthetic multi-agent example.

### Fixed (found in the live test)
- Worker environment without `USER` broke the subscription login lookup.
- Brief placed outside the adapter folder.
- An overly broad deny rule that cancelled write permission in the worktree.
- Orca-folder worktrees classified as Orca's own.
- `verify` repeated on a run already in the `verified` state.

### Known issues
- Level L live test not passed: one component was rejected twice by the independent review; component C, integration with combined tests and delivery into the root checkout were never executed live.
- Differential re-review verified only by deterministic tests, never with a real GPT run.
- Worker permission rules of the Claude CLI not verified live; `codex-cli` and Orca orchestration backends not integrated or not proven.

## [0.1.0] - 2026-12-02

First public release. ProductLab is **alpha**; ProductDev Stable is **beta**.

### Added
- **ProductLab** (alpha): verified research pipeline with strategy (Codex), research (Claude, read-only web), independent source checks, independent review (Codex), a deterministic gate, at most two automatic corrections, checkpoints, timeouts per role, per-project budgets, project profiles and the `/productlab` skill.
- **ProductDev Stable** (beta): consultations (`briefing`, `strategy`, `plan`, `audit`) with a packet scanner and size limit; level S and M development runs with single approval, dedicated worktrees, baseline, sandboxed verification (macOS `sandbox-exec`), independent review, at most two corrections and a delivery document; optional restricted browser checks through AliasMode; the `/productdev` skill.
- Shared ProductLab core reused by ProductDev through a single module, with file pins.
- Documentation (`docs/`) and three synthetic examples (`examples/`).
- Installation helper scripts and tests.

### Notes on validation
- "Certified" is an internal term: pinned file hashes, a live test with real model calls on a synthetic repository or fixture, and deterministic unit tests. It is not a third-party certification.
- The ProductDev live test ran on a synthetic repository with the owner role simulated by the coordinating agent.

### Known issues
- Validated only on synthetic material; macOS only; fixed model identifiers and plan tier; no quota preflight; browser without network isolation. See `docs/limitations.md`.

## 0.3.0 (F4 residual items)
- `scripts/install_engine.py`: isolated installation (own clone, neutral governance, pin, `doctor` check, optional test workspace with skill `productlab-next`). No model call, never touches `~/.claude` or installed engines.
- `templates/governance/`: neutral governance files, separate from any personal governance.
- `memory.py` accepts English or Italian binding-decision headings.

## 0.3.0 (professional revision after the first live evaluation)
- Methods: `strategy.md` rewritten around an entrepreneurial lens, criteria that compare instead of gate, conversation craft; `marketing-sales.md` rewritten; new `channels.md` (building a commercial
  channel without a network) and `customer-behavior.md`; `finance.md` compares scenarios on equal terms; `market-intelligence.md` separates observed, inferred and hypothesized evidence.
- `SKILL.md`: adaptive research (follow-ups from findings, blocked sources, not-found is not negative), independent critique in consultations, develop before asking, known sectors are not the default.
- `consult.py`: a list of lines in a brief text field is accepted instead of rejected.
- `docs/THIRD_PARTY.md`: projects reviewed, licenses, what was taken (principles only).
