# Portability notes

Honest list of what this public copy does and does not do outside the private installation it was
extracted from. `ops/` is ProductLab plus the shared core, `dev/` is ProductDev;
the names are kept because `dev/core.py` imports `ops/` and the pins hash these paths.

## What was changed for the public copy

- Skills live in `skills/` (was `skill/`): updated in `dev/productdev.py`, `ops/gates.py` (canonical
  list) and the tests. The SKILL.md files were rewritten in English and point to `$PRODUCTSTUDIO_HOME`.
- `ops/check_install.py`: the personal notes path is now `PRODUCTSTUDIO_NOTES_DIR`.
- `dev/productdev.py`: the `dossier` consent text no longer names a specific notes app.
- Tests: governance files that are not published (`AGENTS.md`, `studio/*`, `projects/*`) are replaced by
  synthetic stand-ins in `tests/governance/`; `test_browser.py` uses the neutral profile `ProductStudio Dev`.
- `dev/pin.json` was regenerated in this copy with the existing command (`dev/productdev.py pin`) because
  pinned files changed. **This pin only says "these files are the ones the tests ran against". It is not
  the private certification and does not equal it.** `ops/installation.json` was rewritten for this copy: it now lists only the published files with their current hashes and
  `"commit": "public-copy-unversioned"`. That value does not satisfy the commit check in `ops/gates.py`, so ProductLab's
  `doctor` reports `certified: false` here by design.

## Still tied to Orca (ProductLab)

- `ops/productlab.py` (`start`, `resume`), `ops/runner.py` and `ops/check_install.py` need an Orca terminal
  (`ORCA_TERMINAL_HANDLE`) and the `orca` CLI (`orchestration run-create/task-create/task-update`).
  Making it optional would remove a safety gate, so it was not changed. Without Orca, ProductLab can
  still `doctor`, `list`, `new`, `show`, `status`.
- A run also needs `certified: true`: the acceptance evidence (`ops/evidence/`) and the git baseline refer to
  the private repository, so `doctor` reports `certified: false` here by design.
- ProductLab expects governance files at the engine root (`AGENTS.md`, `CLAUDE.md`, `studio/*.md`,
  `studio/policy.json`, `projects/<id>/BRIEF.md`). They are not shipped; `tests/governance/` is a synthetic
  template for the tests only. `ops/runner.py` also hard-codes two fixture project ids used by acceptance.
- `ops/check_install.py` (the private acceptance driver) writes an notes-style `memory-export/` view,
  verifies a ChatGPT Plus account and assumes a canary note exists under `PRODUCTSTUDIO_NOTES_DIR`.
  It is not needed to run the tests. Not verified outside the private setup.

## Still tied to macOS

- `dev/safety.py`: commands of `verify` run under `sandbox-exec` (macOS only); where it is missing the
  verification fails closed. `dev/browser.py` uses `/usr/sbin/lsof` and the macOS AliasMode app.
- `ops/bridge.py` `PERMISSION_ARGS` hard-codes `/opt/homebrew`, `/private/tmp`, `/private/var/folders`.
- `HOME_TOOLCHAINS` lists Unix home dot-folders; fine on Linux, but the sandbox itself is not available.
- Keychain: the code never reads it. Authentication is delegated to the `codex` and `claude` CLIs, which
  keep their own credentials; `ops/bridge.py authenticate()` only runs `claude auth status` and
  `codex login status`. How those CLIs store credentials is outside this repository.
- ProductLab `authenticate()` additionally requires a Claude plan tier of `max_5x` and a ChatGPT login
  (`ops/bridge.py:170-183`): a different plan fails the check.

## What is verified

- `tests/run_all.sh`: ops, dev and tests suites, deterministic, with temporary `HOME`/`PRODUCTDEV_STATE`,
  no network and no model call. Run on macOS with Python 3.13 (and 3.11, see the report of the run).
  `jsonschema` (pip install jsonschema) is a runtime dependency of `ops/bridge.py`, `ops/profiles.py` and `ops/import_proof.py`, not only of the tests; the rest is standard library. On Python 3.11 the `dev` suite passed (57 tests, 1 skip) but `ops` failed with 38 errors only because that interpreter had no jsonschema.
- Skips (all by design): 5 tests in `ops/test_review_gate.py` (`ArchivedReviewTest`) need archived real
  reviews (`ops/fixtures/r1`) of private research that are not published; 1 test in
  `dev/test_productdev.py` (`test_productlab_code_is_untouched`) compares against the private certified
  manifest and is skipped when the governance files are absent. No check was weakened.
- Not verified: any real call to `codex`/`claude`, the Orca integration, AliasMode, Linux or Windows,
  Python below 3.11.

## Consolidated tree (0.3.0 development)

- ProductLab and ProductDev now live in one tree with one copy of the shared core. `tests/test_clean_install.py` copies the tree to a
  temporary folder with a scrubbed environment and a temporary `HOME`, installs the skills (including `methods/`), runs both
  `doctor` commands and uninstalls, and checks that the real home folder is never named. It does not prove anything about Linux,
  Windows, Orca, the CLIs or the sandbox.
- `scripts/regen_pins.py` replaces the manual pin regeneration (see `docs/configuration.md`). It is bookkeeping, not certification.
- Not changed on purpose: the Orca requirement for `start`, `resume` and consultations, the fixed models, `PERMISSION_ARGS` in
  `ops/bridge.py` (a shared core file; changing it would need `--accept-core-change` and a test on every platform it claims), and the
  governance files expected at the engine root. A usable ProductLab install therefore still needs the owner's own governance files,
  a git commit that contains them, a pin made from that commit and an acceptance run: the procedure is not automated yet.
