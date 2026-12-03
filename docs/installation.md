# Installation

ProductStudio is a folder of Python scripts and two Claude Code skills. There is no package to install and no service to run. It was developed on macOS only ([platforms.md](platforms.md)).

## 1. Prerequisites

| Need | Why | Notes |
|---|---|---|
| macOS | Test sandbox and the only tested platform | Linux and Windows are not verified |
| Python 3.9 or newer | Runs the engines and tests | `scripts/check.py` requires 3.9+ (from the standard-library APIs used). The project's tests were run on 3.11 and 3.13 only |
| `jsonschema` Python package | Schema validation of every model answer | Install it in the same Python you run the scripts with |
| Git | Worktrees, diffs, pins | |
| Claude Code CLI (`claude`) | Coordinator, ProductLab researcher | Signed in with a claude.ai account. The engine currently requires plan tier `max_5x`; see [supported-models.md](supported-models.md) |
| OpenAI Codex CLI (`codex`) | Independent opinion and review | Signed in with a ChatGPT account |
| Orca | Needed to launch ProductLab runs (`ORCA_TERMINAL_HANDLE`) | Optional for ProductDev |
| AliasMode | Optional browser checks in ProductDev | macOS application, third party |

## 2. Install Claude Code and the Codex CLI

Follow each provider's official instructions. This project does not repeat or wrap them, because installation commands and supported platforms change.

- Claude Code: the official documentation at https://docs.claude.com/en/docs/claude-code
- Codex CLI: the official repository and documentation at https://github.com/openai/codex
- Orca: https://orca.dev/docs

These links may move; if one does not resolve, use the provider's own site to find the current page. Do not install from sources you cannot trace to the provider.

## 3. Authenticate

Use the official sign-in flow of each tool (the interactive login of `claude` and `codex`). ProductStudio never reads or stores your credentials, never asks for API keys, and removes API-key variables from its child processes. Confirm the state with the tools' own status commands (`claude auth status`, `codex login status`); these are what the engine checks before every call.

Do not run ProductStudio with paid API billing: the code forces subscription logins.

## 4. Get ProductStudio

Clone or download the repository to a folder you control, for example `~/tools/ProductStudio`. Keep it outside any project you will work on. Install the `jsonschema` package in your Python if it is missing.

## 5. Install the skills

```sh
sh scripts/install.sh --dry-run          # shows what would change, changes nothing
sh scripts/install.sh                    # installs
sh scripts/install.sh --skills-dir DIR   # use a different Claude Code skills folder
```

The installer creates two symbolic links, `productlab` and `productdev`, in your Claude Code skills folder (default `~/.claude/skills`, or `$SKILLS_DIR`), so that `/productlab` and `/productdev` become available. It creates the skills folder if it is missing and nothing else, never overwrites an existing entry (it stops with an error instead) and records what it created in `.install-manifest`. Run the dry run first and read its output.

The skills find the engine through an environment variable, which the installer prints at the end. Export it in your shell profile:

```sh
export PRODUCTSTUDIO_HOME="/path/to/ProductStudio"
```

## 6. Verify

```sh
python3 scripts/check.py                 # prerequisites: python, git, codex, claude (version checks only; no login, no network, no model call)
sh tests/run_all.sh                      # runs the unit tests; no model is called
python3 dev/productdev.py doctor         # pin and live-test status of ProductDev
python3 ops/productlab.py doctor         # whether ProductLab is certified here
```

`certified: false` or `pin_ok: false` is not an installation failure by itself: it says the files differ from what was certified. You can still prepare briefings and use consultations that do not need the gate; In this public release ProductLab will refuse to start research: the acceptance evidence and governance files of the original private installation are not shipped and there is no public re-certification procedure yet. See [configuration.md](configuration.md#pins-and-certification-files).

## 7. First synthetic project

Work through [../examples/03-productdev-bugfix](../examples/03-productdev-bugfix/README.md). It builds a tiny throw-away repository, and everything up to the independent review runs without calling a model. Use a temporary `PRODUCTDEV_STATE` so nothing touches your real state.

## 8. Uninstall

```sh
sh scripts/uninstall.sh
```

This removes only the symbolic links recorded by the installer, and only if they still point where they were created (`--dry-run` shows what it would remove). It does not delete your projects. State folders (`~/.productdev`, and `projects/` and `ops/runtime/` inside the engine folder) are kept; delete them yourself if you want to remove past requests and run records. To remove the sign-ins, use the providers' own logout commands.

## Isolated installation and updates (`scripts/install_engine.py`)
`python3 scripts/install_engine.py --home ~/.productstudio/engine --workspace ~/.productstudio/workspace` creates a separate engine copy (own git history, neutral governance, pin verified, not certified)
and a test workspace with the skill under the name `productlab-next`. It never touches `~/.claude`, `~/.codex` or an installed engine, and refuses an existing folder or an uncommitted source.

**Engine state lives inside the engine home** (`projects/<topic>/`, `ops/runtime/`, `ops/evidence/`), untracked by git. This is the current design, kept as is: an engine home is therefore both the code
and its working data. There is no in-place upgrade. To update, install a new copy next to the old one with other folder names, copy over the `projects/<topic>` folders you want to keep (they are plain
files; consultation state resumes from them), point the workspace's `.claude/settings.json` (`PRODUCTSTUDIO_HOME`) at the new home, and remove the old copy yourself when you no longer need it.
Separating code from state (a configurable state directory) is a known improvement for a later phase.

**Notes and memory.** The rule on reading the owner's notes is part of `SKILL.md`, so any installation of the skill carries it. The test workspace also gets a `CLAUDE.md` with the same scope; whether the skill alone suffices against a global read-the-index instruction has not been verified (see `docs/evaluation/FINDINGS-run2.md`).
