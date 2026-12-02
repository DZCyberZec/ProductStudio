# Architecture

ProductStudio combines two roles of AI tooling and keeps a deterministic layer between them.

- **Claude Code** coordinates, writes code, runs tests and, optionally, drives a browser. In ProductLab, Claude (through the Claude CLI) also performs the web research.
- **OpenAI Codex CLI** (signed in with a ChatGPT account) provides an independent second opinion: strategy, planning and independent review.
- **Scripts** decide what is sent to a model, run the approved commands, count calls and corrections, validate every answer against a JSON schema and apply the acceptance gate. A model never writes the gate result.

## Layout

| Folder | Content |
|---|---|
| `ops/` | The ProductLab engine and the shared core: `bridge.py` (CLI adapter), `gates.py` (state, locks, checkpoints), `runner.py` (review gate), `research.py` (research pipeline), `sources.py` (source verification), `profiles.py` (project profiles), `productlab.py` (entry point), JSON schemas, and tests |
| `dev/` | ProductDev: `productdev.py` (entry point), `core.py` (the only module importing `ops/`), `safety.py` (what may leave the machine, the test sandbox), `browser.py` (restricted browser client), prompts, schema, tests |
| `skills/` | The two Claude Code skills, `productlab` and `productdev`, that drive the engines on the user's behalf |
| `docs/`, `examples/` | This documentation and the synthetic examples |

## Shared core

ProductDev reuses the ProductLab core without modifying it. `dev/core.py` imports `bridge`, `gates` and `runner.review_accepts`, and lists the core files it depends on (`CORE_FILES`). The ProductDev pin covers those files plus its own code, schemas, prompts and skill. A change to a core file invalidates the ProductDev pin; the reverse is not true. `productdev.py doctor` lists any difference from the ProductLab installation in `productlab_files_changed`.

## Roles and contracts

The agent produces content and judgements. The runner assigns authority and provenance: task IDs, hashes, identities, usage, test receipts and the gate decision. Output formats are JSON schemas that forbid additional properties; the runner validates the whole payload again and never repairs a non-conforming field. The ProductLab contracts are in [../ops/CONTRACTS.md](../ops/CONTRACTS.md) (written in Italian).

## Orchestration

```mermaid
flowchart TD
    O[Owner request in chat] --> C[Claude Code: coordinator and engineer]
    C -->|briefing, spec, criteria| S{Deterministic layer<br/>scripts, schemas, gates}
    S -->|strategy / plan / review packet| X[Codex CLI: independent opinion]
    X -->|JSON validated by schema| S
    C -->|research: WebSearch / WebFetch| R[Claude CLI: researcher]
    R -->|sources and claims| S
    S -->|source check: independent HTTPS GET| S
    C -->|code in a dedicated worktree| W[(Worktree)]
    W -->|approved commands, sandboxed| T[Tests and browser checks]
    T -->|logs and hashes| S
    S -->|ACCEPT and criteria met| D[Delivery document<br/>not a merge, not a deploy]
    S -->|rejected, max 2 corrections| C
    D --> H[Owner decision]
```

## What is deliberately not automated

Merge, push, deploy, publication, purchases, outbound messages and any change of strategy or acceptance criteria stay with the owner. See [governance.md](governance.md).
