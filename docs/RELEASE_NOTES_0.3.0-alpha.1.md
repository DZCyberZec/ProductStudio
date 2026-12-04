# ProductStudio v0.3.0-alpha.1

Pre-release. ProductLab is alpha and **not professionally validated**; its structured research is **not certified**; ProductDev level L remains **experimental**.

## Highlights
- **ProductLab is now a strategic and entrepreneurial consultant** for a business owner, built on Claude Code with Codex CLI (GPT) as an independent specialist colleague, through your existing subscriptions. No paid API is required.
- **A short core skill** (about 1,900 words) with identity, quality standards, memory, research, GPT and authorizations; **six craft notes** (strategy, market intelligence, marketing and sales, finance, channels, customer behavior); engine procedures in `operations.md`, read only when the engine is used.
- **Bounded memory**: a new exploration does not start from earlier conclusions; history is read only on request or for a stated reason.
- **Consultations through the engine**: briefs, receipts, call budgets, explicit model and effort, no fallback.
- **Isolated installer** (`scripts/install_engine.py`) that creates a separate engine copy and a test workspace without touching `~/.claude` or `~/.codex`.
- **Evaluation material**: rubric, briefs, transcript metrics, and a short, honest record of a small internal comparison (`docs/evaluation/FINDINGS-run2.md`).
- Third-party ideas reviewed with licenses and attribution in `docs/THIRD_PARTY.md`; no code or text was copied.
- ProductDev Stable (levels S and M, beta) is unchanged.

## Status
| Area | Status |
|---|---|
| ProductLab conversation and consultations | Alpha, not professionally validated |
| Informational web research in conversation | Experimental |
| Structured research (`start`, `resume`) | Not certified; not runnable from a fresh checkout |
| ProductDev S and M | Beta |
| ProductDev L | Experimental (on the `experimental` branch) |
| Linux and Windows | Not verified |

## Known limitations
- The live comparison had one answer per variant and one blind reviewer; the difference between the new and previous skill is small and may be noise.
- Offline tests check documents, wiring and gates, not answer quality.
- Whether the memory rule alone overrides a global "read the notes index" instruction is untested.
- macOS only verified; fixed model identifiers and plan tier; no quota preflight. See `docs/limitations.md`.
