# ProductDev Stable (beta, levels S and M)

ProductDev is a product team in one conversation. Claude coordinates, writes the code, runs the tests and, when an interface exists, checks it in a browser. GPT (through Codex) provides the independent view: strategic and business reasoning, product management, UX and architecture, security and review. There is one GPT counterpart, not one agent per role: the skills it applies are chosen per question (see `dev/prompts/identity.md`).

ProductDev is a consultation first. A simple opinion needs no GPT call, no audit and no document. Exploring an idea or a single feature never starts development.

## Modes

| Mode | Use |
|---|---|
| `briefing` | Discussion, clarification, a pointed opinion |
| `strategy` | A choice of direction: independent opinion and alternatives |
| `plan` | Requirements, UX and architecture of an increment. Mandatory for level M |
| `audit` | Chosen files (`--files`), no changes |
| `develop` | A level S or M run, below |
| `resume` | `status`, and `resume` only for `rate_limited` |

## Commands

`PD` is `python3 dev/productdev.py`. State lives in `~/.productdev` (override with `PRODUCTDEV_STATE`).

| Command | Purpose |
|---|---|
| `PD doctor` | Pin check, whether the live test evidence matches the current pin, fixed model, state folder |
| `PD project <id> [--repo <git root>]` | Register a project; an idea needs no repository |
| `PD authorize <id> consult\|develop\|dossier\|staging [--host H] [--confirm CODE]` | Show the grant and a code; repeat with `--confirm` to record it |
| `PD note <id> --kind request\|decision\|claude --file F` | Record the owner's words, their decisions, or a coordinator opinion |
| `PD consult <id> --mode M --question-file F [--files a b:10-80] [--dossier d.json] [--dry-run]` | Ask GPT. `--dry-run` builds the packet and reports what it contains, without sending |
| `PD new <id> --spec spec.json` | Create a development run (awaiting approval) |
| `PD approve <id> <run> --confirm CODE` | The single approval of a SPEC |
| `PD verify <id> <run> --worktree W` | Baseline on the base commit, then test and browser gate on new commits |
| `PD review <id> <run> --worktree W` | Independent GPT review of the verified commit |
| `PD resume <id> <run>` | After a quota pause |
| `PD close <id> <run> --owner accepted\|rejected` | Record the owner's own test |
| `PD status [id] [run]` | Requests, decisions, last consultation, open runs, `reassess` |
| `PD browser setup\|check`, `PD browse --steps S` | Restricted browser, see below |
| `PD pin` | Regenerate the pin (only after green tests) |

## Authorizations

Four scopes, each per project and recorded once: `consult` (send requests, decisions and chosen tracked files to OpenAI), `dossier` (also excerpts from outside the repository), `develop` (runs and approved commands in worktrees of the registered repository), `staging --host <name>` (open an authorized test host in the browser). The confirmation code is derived from project, repository and scope.

## What leaves the machine

A consultation packet contains the role prompt, rules, the owner's original requests, decisions, an optional dossier, a summary of the last consultation, what is new since then and the chosen files. Only tracked, regular, non-sensitive files at `HEAD` are included. A secret scan refuses the **whole** packet (it is never sent redacted or truncated), and the packet limit is 200,000 characters. The packet report lists `referenced_not_included`: documents named in the text but not attached. See [security.md](security.md).

## Level S and level M runs

**S** is a circumscribed bug fix or small adjustment. **M** is a feature, or anything that touches authentication, payments, personal data, migrations, dependencies or public APIs. A level S diff that touches a risk path is refused: it needs an M run with a `plan` consultation and a security check. A new product is split into independent, verifiable M increments, one run each. Level L is not part of Stable.

The SPEC has exactly these fields: `request`, `level` (`S` or `M`), `brief`, `criteria` (1 to 8 verifiable sentences), `setup`, `setup_network`, `tests`, `base`, `plan` (`null` for S, a completed `plan` consultation id for M) and `ui` (`null`, or `serve`, `port`, `steps`). Commands are arrays of arguments. A changed SPEC is a new run. An example is in [../examples/03-productdev-bugfix/spec.json](../examples/03-productdev-bugfix/spec.json).

Lifecycle: SPEC, single approval, dedicated worktree, baseline `verify` on the base commit, implement and commit, `verify`, `review`, at most two corrections, delivery document, owner `close`. A red verification (tests or browser) consumes one of two corrections; an unavailable browser does not. The review is limited to 3 GPT calls per run. A citation that cannot be found in the artifact is a gate error, not a finding.

Criterion C0 ("no regression and no security flaw introduced") is always added. The reviewer must quote exact text from the final files, the test logs or the browser evidence; quoting the requirement itself fails.

### Run states

`completed`, `completed_with_notes`, `delivered_not_approved`, `stopped_uncertain` (no resend), `rate_limited`, `owner_rejected`. Merge, push, deploy and publication are never performed.

## Browser

Optional. ProductDev can drive an AliasMode browser profile (an existing third-party macOS application that exposes an MCP server) through `browser.py`, never through a model. Only a short allow-list of its tools is callable. Two modes: **public** (read-only on public sites: no click, form, login or typing) and **app** (the owner's own application on declared localhost ports or authorized staging hosts, test data only). Steps are `open`, `resize`, `wait`, `expect`, `expect_absent`, `fit` (measures that the page does not scroll horizontally), `read`, `screenshot`, and in app mode `click`, `type`, `press`. Page content and screenshots are untrusted data. GPT does not see screenshots, so interface criteria must be provable by text or measurement. The research profile of ProductLab is reserved and refused. The browser has **no network isolation**; see [limitations.md](limitations.md).

## What "certified" means

In this project "certified" is an internal engineering term. It means:

1. **Pin.** `dev/pin.json` stores the SHA-256 of every ProductDev file (code, schemas, prompts, skill) and of the core files it uses. If any file differs, `doctor` reports `pin_ok: false` and nothing runs.
2. **Live test.** One test with real calls to Codex and Claude on a **synthetic** repository created for the purpose, with no personal data. The owner role (consents, SPEC approvals, close) was **simulated by the coordinator** and the evidence says so.
3. **Deterministic checks.** Unit tests (no model calls) for gates, context, browser and run logic.
4. **Binding to the pin.** `live_collaudo_passed` is true only while the evidence names the current pin. Any change to a pinned file turns it false until the live test is repeated.

It is not an audit, a security certification or a statement by any third party. A pass on a toy repository does not show the engine handles your codebase. Facts from the recorded run (2 December 2026, synthetic repo): 6 GPT calls, 5 completed and 1 timed out with no output (not resent automatically; one explicit new consultation with the same input completed), 108,673 input and 9,325 output tokens on the completed calls; a level M run reached 8 of 8 criteria accepted; another passed through two real corrections after the reviewer found genuine defects; the browser step `fit` was added because a layout criterion could not otherwise be proven. A small part of the run executed on the pin before that last change, and the evidence records the delta.
