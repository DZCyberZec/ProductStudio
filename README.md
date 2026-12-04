# ProductStudio

![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)
![Python: 3.13 tested](https://img.shields.io/badge/python-3.13%20tested-blue)
![Status: alpha / beta](https://img.shields.io/badge/status-alpha%20%2F%20beta-orange)
![Platform: macOS only verified](https://img.shields.io/badge/platform-macOS%20verified-lightgrey)

**A strategic and entrepreneurial consultant (ProductLab) and a product-development team (ProductDev), both built on Claude Code and OpenAI Codex CLI and run through the subscriptions you already have.**

ProductStudio is an open source project by [CyberZec](https://cyberzec.it), licensed under Apache-2.0. It is pre-1.0 software; this is **v0.3.0-alpha.1**. ProductLab is **alpha** and has not been professionally validated; ProductDev Stable is **beta**. The experimental level L is a preview that **did not pass its live test**. Read the [limitations](docs/limitations.md) before relying on any part of it.

> Independent project. Not affiliated with, endorsed by or sponsored by OpenAI, Anthropic or Orca. Claude and Claude Code are trademarks of Anthropic; OpenAI, ChatGPT and Codex are trademarks of OpenAI. ProductStudio drives their official command-line tools with your own subscriptions and does not bundle them.

## Contents

[What it is](#what-it-is) · [The problem](#the-problem) · [Not a prompt collection](#how-this-differs-from-a-collection-of-prompts) · [Architecture](#architecture) · [ProductLab](#productlab) · [ProductDev](#productdev) · [Orchestration diagram](#orchestration) · [Examples](#usage-examples) · [Quick start](#quick-start) · [Prerequisites](#prerequisites) · [Installation](#installation) · [Models and backends](#models-and-backends) · [Quality profiles](#quality-profiles-fast-balanced-strict) · [Quota and budget](#quotas-and-budgets) · [Security](#security-and-privacy) · [Feature status](#feature-status) · [Limitations](#known-limitations) · [Roadmap](#roadmap) · [Contributing](#contributing) · [License](#license)

## What it is

- **ProductLab** is a senior strategic and entrepreneurial consultant for a business owner. It brings professional competence in strategy, marketing and sales, market intelligence, business economics, distribution channels and customer behavior, and works in an ordinary conversation: it explores directions, develops them (buyers, motivations, offer, distribution, advantages, growth, economics), challenges its own assumptions and says what it does not know. Claude Code leads; Codex CLI (GPT) is an independent specialist colleague it can bring in, in any phase, when that improves the result.
- **ProductDev** remains the component for product design, software development and independent review. It is separate: strategic consulting and software development are different jobs and different skills.

What sets it apart, as designed (see [Feature status](#feature-status) for what is and is not verified):

- **Collaboration between models** through your existing subscriptions (Claude and ChatGPT sign-ins). No paid API is required, and paid-API variables are removed from child processes.
- **Independent specialist consultations**: GPT answers a question without seeing your thesis, takes a role (entrepreneur, marketing, finance, critic) or contests a conclusion; there is no mandatory call and no fixed sequence.
- **Modular skills**: a short core skill (identity, standards, memory, authorizations) plus six craft notes and an engine procedure file read only when needed.
- **Optional memory**: the skill can use your own notes folder, but a new exploration does not start from earlier conclusions; history is read only when you ask for continuity.
- **Authorizations and budgets**: web research, GPT calls, spending and external actions need your explicit yes, with ceilings that are limits, not targets.
- **Informational research** inside the conversation, with sources opened and read, claims traceable and gaps stated; separate from the gated, structured research pipeline.
- **Portable installation**: an isolated installer creates an engine copy and a test workspace without touching your Claude or Codex configuration.

## The problem

Asking one AI model to research a market, decide a strategy, write the code and then judge its own work produces fluent output that is hard to trust. The same model grades its own homework, sources are not checked, a long task dies on a usage limit and has to start over, and nobody can say afterwards what was actually tested.

ProductStudio is an attempt to make that workflow checkable: different models for producing and judging, scripts that verify evidence and count calls, and a clear record of what was and was not validated.

## How this differs from a collection of prompts

| A prompt collection | ProductStudio |
|---|---|
| Text that asks a model to behave | Python scripts that run the work and apply gates; prompts are one part |
| One model plays every role | The author and the independent reviewer are different models and identities; the reviewer cannot edit the work it assesses |
| "Trust me, I tested it" | Tests count only if a command really ran, with exit code and log hash |
| Sources are cited by the model | Each source is re-fetched by a script over HTTPS and the quotation is looked up in the page |
| Restart after a failure | Checkpoints; a call whose result is unknown is never resent automatically |
| Everything the model asks for | A sandbox for tests, a secret scan on what leaves the machine, owner approval bound to a code |

It is also not an autonomous agent platform. The owner stays in the loop: nothing is merged, pushed, deployed or published without a separate request.

## Architecture

- **Claude Code** coordinates, codes and tests. **Codex CLI** (ChatGPT login) gives the independent opinion and review.
- **`ops/`** is the ProductLab engine and the shared core (CLI adapter, gates, review gate, source checks).
- **`dev/`** is ProductDev. It reuses the core unchanged through one module.
- **`skills/`** holds the two Claude Code skills that run the engines on your behalf.

Details: [docs/architecture.md](docs/architecture.md).

## ProductLab

**Consultation first.** Most use is a conversation: `/productlab` and a question about an opportunity, a market or a business choice. The skill (`skills/productlab/SKILL.md`) is deliberately short; craft notes in `skills/productlab/methods/` (strategy, market intelligence, marketing and sales, finance, channels, customer behavior) are read when the question touches them, and `operations.md` only when the engine is used (GPT consultation, status, structured research). Credits to the open-source projects whose ideas informed the methods are in [docs/THIRD_PARTY.md](docs/THIRD_PARTY.md); no code or text was copied from them.

**What was observed, and what was not.** In a small internal comparison (one answer per variant, blind-scored) the current skill did better than Claude without it, and the difference from the previous skill version was small. One case with web research and two GPT consultations was run and read by its author only. This is not a validation: see [docs/evaluation/FINDINGS-run2.md](docs/evaluation/FINDINGS-run2.md).

**Structured research (alpha, not certified).** The gated pipeline below is separate from the conversation.

**Release limitation.** In this public release the ProductLab research runner (`start` and `resume`) cannot be started from a fresh checkout: it expects the governance files and the acceptance evidence of the private installation it was extracted from, and an Orca terminal, and there is no public re-certification procedure yet. `doctor`, `list`, `new`, `show` and `status` work, and the core it shares with ProductDev (CLI adapter, gates, source checks, profiles) is covered by the deterministic tests.

*Alpha.* Verified market and strategy research: **strategy** (Codex) then **research** (Claude, read-only web) then **source check** (independent HTTPS fetch, quotation lookup, hashes) then **independent review** (Codex), with a deterministic gate and at most two automatic corrections. A `GO` is a proposal, never an authorization to build or spend. Not a software-writing tool. See [docs/productlab.md](docs/productlab.md).

## ProductDev

*Beta (levels S and M).* A product team in one conversation: strategy, product, UX, architecture, security and review from an independent GPT counterpart; coding, tests and optional browser checks from Claude. Development runs follow SPEC, single approval, dedicated worktree, baseline, implementation, sandboxed verification, independent review, at most two corrections, delivery document, owner decision. See [docs/productdev.md](docs/productdev.md).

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

## Usage examples

Synthetic and reproducible. See [examples/](examples/README.md).

1. [Market research with ProductLab](examples/01-market-research-productlab/README.md) on a neutral invented topic.
2. [Strategic evaluation](examples/02-strategic-evaluation-productlab/README.md) of a fictional software product.
3. [A bug fix with ProductDev Stable](examples/03-productdev-bugfix/README.md) on a tiny synthetic repository. Everything up to the review step was checked without calling any model.

The experimental multi-agent example is on the `experimental` branch.

## Quick start

```sh
git clone <repository-url> ProductStudio && cd ProductStudio
sh scripts/install.sh --dry-run     # see what would change
sh scripts/install.sh               # link the skills into Claude Code
python3 scripts/check.py            # check prerequisites (no login, no model call)
export PRODUCTSTUDIO_HOME="$PWD"       # the skills find the engine through this variable
```

Then, in Claude Code, say `/productdev` to discuss a software idea or start a change, or `/productlab` to scope a verified research run. Try the [synthetic bug-fix example](examples/03-productdev-bugfix/README.md) first.

## Prerequisites

macOS, Python 3.11 or 3.13 (tested; 3.9+ is syntax-compatible but not tested) with `jsonschema`, Git, the Claude Code CLI signed in with a claude.ai account, the OpenAI Codex CLI signed in with a ChatGPT account. Orca is needed to start ProductLab runs; AliasMode is optional for browser checks. The engine currently requires the `max_5x` Claude plan tier. See [docs/installation.md](docs/installation.md).

## Installation

Install Claude Code and Codex with each provider's official instructions (this project does not wrap them), authenticate with their official sign-in, then:

| Action | Command |
|---|---|
| Install skills | `sh scripts/install.sh [--dry-run] [--skills-dir DIR]` |
| Uninstall | `sh scripts/uninstall.sh` |
| Check prerequisites (versions only) | `python3 scripts/check.py` |
| Run tests (no model calls) | `sh tests/run_all.sh` |

Full guide: [docs/installation.md](docs/installation.md). A pinned file that differs from the certified version makes the engine report `certified: false` or `pin_ok: false`: see [docs/troubleshooting.md](docs/troubleshooting.md).

## Models and backends

Only what the code declares:

| Role | CLI | Model identifier in code |
|---|---|---|
| Strategy, plan, independent review | Codex CLI, ChatGPT login | `gpt-6.2-astra`, effort `high` |
| ProductLab research and execution | Claude CLI, claude.ai login | `sonnet`, effort `medium` |
| Coordination and coding | Claude Code (your interactive session) | whatever you run it with |

No direct API, no other providers, no automatic fallback or account switching. Details and caveats: [docs/supported-models.md](docs/supported-models.md).

## Quality profiles (FAST, BALANCED, STRICT)

| | Stable (v0.1.0) | Experimental (v0.2.0-experimental.1) |
|---|---|---|
| FAST / BALANCED / STRICT | **Not available** | Available, partly validated live |
| What Stable does instead | One fixed path: every run ends with an independent review (levels S and M), at most two corrections | Profiles tune when a review is needed, how many corrections, and re-review depth. Setting STRICT restores the Stable behaviour |

See [docs/multi-agent.md](docs/multi-agent.md) and, on the `experimental` branch, `docs/experimental-level-l.md`.

## Quotas and budgets

ProductStudio uses your subscriptions, not API billing, so cost is **quota**, not money per call. Controls that exist:

- ProductLab: per-project ceilings (web calls per call and in total, 8 model calls, a token ceiling) with three sizes; ceilings, not targets.
- ProductDev: at most 3 review calls per run, 1 call per consultation, 2 corrections, a 200,000-character packet limit.
- Timeouts per role; a usage limit pauses the run with a checkpoint and `resume` continues later.
- There is no quota preflight. Quota is checked by hand.

See [docs/configuration.md](docs/configuration.md) and [docs/checkpoints.md](docs/checkpoints.md).

## Security and privacy

No telemetry and no server. Models run through official CLIs with tools off or read-only, paid-API variables removed, tests in a macOS sandbox, a secret scan that refuses the whole packet, sensitive file names refused, web pages and repository content treated as data. Known gaps include no network isolation in the browser and a pattern-only secret scan. See [docs/security.md](docs/security.md) and [SECURITY.md](SECURITY.md).

## Feature status

**v0.3.0-alpha.1, by status.**

| Capability | Status |
|---|---|
| ProductLab strategic conversation (skill, six craft notes, optional memory rule) | **Available, alpha.** Not professionally validated; offline tests check documents and wiring, not the quality of answers |
| GPT consultations from ProductLab (briefs, receipts, budgets) | **Available, alpha.** Needs a clean pin and an Orca terminal; exercised live on a few synthetic and internal cases only |
| Isolated installer and test workspace | **Available**, offline-tested; the engine copy it creates reports `certified: false` |
| Informational web research inside the conversation | **Experimental.** Depends on the model following the skill; no mechanical check |
| ProductLab structured research (`start`, `resume`) | **Not certified.** Cannot start from a fresh checkout; needs the owner's own acceptance run |
| Evaluation material (rubric, briefs, transcript metrics) | **Available**; the comparison so far is small and internal |
| ProductDev levels S and M | **Beta**, unchanged in this release |
| ProductDev level L, multi-agent profiles | **Experimental**, on the `experimental` branch; level L did not pass its live test |
| Linux and Windows | **Not verified** |

The table below is the earlier per-release breakdown for ProductLab's pipeline and ProductDev.

| Feature | Stable v0.1.0 | Experimental v0.2.0-experimental.1 | Maturity |
|---|---|---|---|
| ProductLab research pipeline | Included as code and tests; `start`/`resume` not runnable from a fresh checkout | Same | **Alpha** |
| ProductDev consultations (briefing, strategy, plan, audit) | Included | Included | **Beta** |
| ProductDev levels S and M with sandboxed verification and independent review | Included | Included | **Beta** |
| Browser checks (AliasMode, optional) | Included | Included | Beta (no network isolation) |
| Level L product plans with several increments | Not included | Included | **Experimental Preview**, did not pass its live test |
| Concurrent `claude-cli` workers, disjoint file ownership | Not included | Included | Experimental Preview |
| FAST / BALANCED / STRICT profiles, risk classification, differential review | Not included | Included | Experimental Preview, differential review verified only deterministically |
| Worktree lifecycle, integration branch, delivery into the root checkout | Dedicated worktree only | Included | Experimental Preview, not completed live |
| Linux / Windows | Not verified | Not verified | n/a |

**What "certified" means here.** It is an internal term, not a third-party certification. A component is *certified* when (1) the exact files are pinned by SHA-256, (2) a test with real calls to the models was run on a synthetic repository or fixture, and (3) deterministic unit tests pass. Any change to a pinned file removes the certification until the checks are repeated. ProductDev Stable (levels S and M) passed such a test on a synthetic repository, with the owner role simulated by the coordinating agent, on the **private** files this repository was extracted from. The published files differ (public clean-up, new pin), so in this repository `live_collaudo_passed` is `false` and the public tests do not repeat the live test. A pass on a toy repository does not show the engine copes with your codebase. See [docs/productdev.md](docs/productdev.md#what-certified-means).

**Level L did not pass.** In its live test on a synthetic product, one of the increments was rejected twice by the independent review and the full flow of acceptance, integration and delivery was never completed. It must not be used on real products. It is published for transparency on the `experimental` branch and in the pre-release `v0.2.0-experimental.1`.

## Known limitations

Pre-1.0; validated only on synthetic material; fixed model identifiers and plan tier; macOS only; no quota preflight; browser without network isolation; coordinating session has shell access, so gates guard against mistakes and not tampering. Full list: [docs/limitations.md](docs/limitations.md).

## Roadmap

Direction, not promises, with no dates:

- Make the engines portable beyond one machine setup (platforms, model and plan configuration).
- Repeat the level L live test in full before any claim about it.
- A quota preflight; selective read-only access to archived evidence instead of large prompt blocks.
- Generalize the research reviewer beyond commercial research.
- Verification on Linux and Windows.

## Contributing

Contributions are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) and the [Code of Conduct](CODE_OF_CONDUCT.md). Please keep changes small and tested, state what you validated, and do not claim certification. Note that changing a pinned file affects certification: say so in your pull request.

## License

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).

## CyberZec

ProductStudio is published by CyberZec, https://cyberzec.it.
