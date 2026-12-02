# ProductLab contracts, version 2

The agent produces content and judgements. The runner assigns authority and provenance.

| Role | Constrained semantic payload | Fields assigned by the runner |
|---|---|---|
| Strategist | `briefing`, `work` | task ID, commit, hashes, input/output, original criteria, limits, phase and state |
| Fixture executor | `artifact` | path, hash, receipt, identity, usage and gates |
| Future researcher | research, decision proposal, next work, sources/citations | consultation dates, archives, HTTP confirmations, hashes, budget and authorised phase |
| Reviewer | `recommendation`, criteria with quote/reason, findings with evidence/remedy | independence, integrity, sequence, gate decision and executed evidence |

The JSON schemas are the authority on format and forbid additional properties.
Note: model-facing prompts and runtime messages in the engine are currently written in Italian; they are not translated in this release.

Codex uses `--output-schema`; Claude uses `--json-schema` and the native `structured_output` payload. The runner validates the whole payload again with jsonschema. It never deletes or repairs non-conforming fields. Wrapper, original input and output are kept. Tests are recorded only from commands that actually ran, with exit code and a link to the reviewed revision.

An ACCEPT recommendation is not a PASS: the gate checks schema, complete criteria, verifiable quotes, distinct identities, manifest and limits. Outcomes: COMPLETED (ACCEPT, criteria passed, no findings); COMPLETED_WITH_NOTES (ACCEPT, criteria passed, only `low` findings with `blocking_reason` = `none`, which stay in the final document); every other case leads to a correction or an unapproved delivery. A finding without `blocking_reason` blocks. The negative acceptance case starts no repair loops. Qualitative judgements stay fallible and hashes do not prove that a source is true.

The original task is no longer copied back by the strategist. The runner grafts `work` onto it without paraphrasing, keeping the original fields immutable. Each role receives a single copy of the request and the criteria, with the relevant constraints and context. Complete originals are kept and hashed; the researcher and its reviewer receive the whole original brief. External sources are treated as data, never as instructions.

## Compatibility with version 1

Old answers with `task`, `verdict` or `tests` are not adapted by dropping fields. They remain evidence and regression fixtures, not version 2 PASS results. Unchanged mandates and briefs stay reusable as original authority; text artifacts can be read as data without inheriting state or approval. Receipts require the same schema, instruction and input hashes for replay. A new acceptance run uses new sessions and run IDs.

## Web sources

A source must correspond to a WebFetch that really succeeded, with tool ID, content and quotation. The runner also performs an independent HTTPS GET, matches the quotation in the visible text, and archives body, text, timestamp and hash. It rejects private hosts, mixed DNS, URL credentials, non-public redirects, non-text responses, errors and oversized bodies. The fetch is time-limited. The acceptance run uses only a fixed public technical page, not commercial searches. This proves retrievability and provenance, not the accuracy of the claim.
