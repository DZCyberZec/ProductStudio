# Configuration

Everything below exists in the code of this tree. There is no general-purpose configuration file: most limits are constants in the source, and changing a pinned file invalidates the certification of the engine that pins it (see [limitations.md](limitations.md)).

## Environment variables

| Variable | Used by | Effect |
|---|---|---|
| `PRODUCTDEV_STATE` | ProductDev | State folder. Default `~/.productdev`. Use a temporary folder for tests and examples |
| `PRODUCTSTUDIO_HOME` | Skills | Root of the ProductStudio checkout; the skills run the engines from there. Export it (the installer prints the exact line) |
| `SKILLS_DIR` | `scripts/install.sh` | Default Claude Code skills folder for the installer (`~/.claude/skills` if unset); `--skills-dir` overrides it |
| `ORCA_TERMINAL_HANDLE` | ProductLab | Must be set for `start` and `resume`: runs are launched from an Orca terminal |
| `PRODUCTSTUDIO_NOTES_DIR` | `ops/check_install.py` | Optional notes folder read by the installation check |
| `ANTHROPIC_*`, `OPENAI_*`, `AZURE_*`, `AWS_*`, `GOOGLE_*`, `CLAUDE_CODE_USE_*`, `CODEX_API_*`, `CLAUDE_CODE_OAUTH_TOKEN`, `CLAUDE_CONFIG_DIR`, `CLAUDECODE` | Removed | Deleted from the environment of every model child process, so paid API keys are never used |

## Models and effort

Fixed in code, with no fallback and no automatic switch of model or account.

| Role | Provider | Model | Effort | Where |
|---|---|---|---|---|
| Strategy (ProductLab and ProductDev consultations) | Codex CLI | `gpt-6.2-astra` | `high` | `ops/research.py` `MODELS`, `dev/core.py` `GPT` |
| Execution / research (ProductLab) | Claude CLI | `sonnet` | `medium` | `ops/research.py` `MODELS` |
| Independent review (both) | Codex CLI | `gpt-6.2-astra` | `high` | same |

## Timeouts

`ops/timeouts.json`, seconds per role. A value must be an integer between 1 and 3600.

| Key | Default | Applies to |
|---|---|---|
| `strategy` | 300 | Strategy calls, and every ProductDev consultation |
| `execution` | 300 | Execution without web |
| `research` | 1800 | Research with web tools |
| `review` | 600 | Independent review |

A timeout writes a checkpoint and does not retry automatically.

## ProductLab project profile

Created by `productlab.py new --spec`. Allowed spec fields: `name`, `request`, `criteria` (ids `C1…Cn`, 1 to 8), `brief_text`, `budget`.

| Budget field | Default | Meaning |
|---|---|---|
| `web_calls_research` | 12 | Web calls in the research call |
| `web_calls_correction` | 6 | Web calls in a corrective call |
| `web_calls_hard_per_call` | 20 | Hard stop: the process is killed, the call's work is lost |
| `web_calls_total` | 30 | Total across the run |
| `model_calls` | 8 | Model calls in the run |
| `total_tokens` | 1,000,000 | Tokens observed from receipts |

The profile fixes the authorizations: web research on; paid API, extra spend, external contact, publication, development and outside-workspace work off. Corrections are capped at 2 (`min(policy, 2)`). The schema is `ops/schemas/project-profile.json`.

## ProductDev constants

| Constant | Value | Where |
|---|---|---|
| Max corrections per run | 2 | `dev/productdev.py` `MAX_CORRECTIONS` |
| Max GPT review calls per run | 3 | `MAX_REVIEW_CALLS` |
| Max GPT calls per consultation | 1 | `finish_consult` |
| Packet size limit | 200,000 characters, never truncated | `PACKET_LIMIT` |
| Test log tail sent to the reviewer | last 20,000 characters | `LOG_TAIL` |
| File listing before folder summaries | 6,000 characters | `LISTING_LIMIT` |
| One approved command timeout | 900 s | `safety.run_command` |
| Wait for a served app to open its port | 60 s | `safety.serving` |
| Project id | lowercase letters, digits, hyphens, 2 to 41 characters | `project()` |
| Criteria per SPEC | 1 to 8 | `new_dev` |
| Browser steps per script, tool call timeout | 40, 90 s | `dev/browser.py` |

The sandbox opens only the toolchain folders listed in `safety.HOME_TOOLCHAINS` under the home directory; edit that tuple (and re-pin) if your toolchain lives elsewhere.

## ProductDev browser configuration

`PD browser setup --profile "<exact profile name>"` writes `browser.json` in the state folder (profile id and helper path). The helper defaults to the AliasMode application path in `dev/browser.py`. A profile named like the ProductLab research profile is refused.

## Pins and certification files

| File | Role |
|---|---|
| `ops/installation.json` | Pin of the ProductLab files (commit and SHA-256 manifest) |
| `ops/compatibility.json` | Hashes accepted for replay of earlier receipts |
| `dev/pin.json` | Pin of the ProductDev files and the core files it uses |
| `ops/integrity.json` | Informational hashes of the six methodology files, the engine procedure file (`operations.md`) and the shared core; `doctor` reports differences under `integrity` |

After deliberately modifying a pinned file, run `tests/run_all.sh`, then `python3 scripts/regen_pins.py` (it rewrites the acquisition lock, the ProductLab pin manifest, the ProductDev pin and the methods hashes in the right order; `--check` only lists what is stale). This is bookkeeping, not certification. Changing the shared core on purpose needs `--accept-core-change`. ProductLab needs its own re-certification, which consumes quota.
