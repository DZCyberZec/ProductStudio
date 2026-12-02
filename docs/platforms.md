# Platforms

## Verified

**macOS only.** ProductStudio was developed and exercised on macOS (Apple silicon, Homebrew-style paths). Nothing else was tried.

## Not verified

**Linux and Windows are not verified.** They may work for the read-only parts and the pure-Python tests, but this has not been checked and nothing is promised.

## macOS-specific components

| Component | Where | Consequence elsewhere |
|---|---|---|
| `sandbox-exec` test sandbox | `dev/safety.py` | ProductDev `verify` fails closed without it, so a development run cannot pass its test gate |
| Codex permission profile that reads `/opt/homebrew` and denies `/private/tmp`, `/private/var/folders` | `ops/bridge.py` | Paths differ on other systems; model calls may fail or run with a different effective permission set |
| AliasMode application path and `lsof` at `/usr/sbin/lsof` | `dev/browser.py` | Browser checks unavailable |
| macOS Keychain | Experimental workers only: the subscription login of the Claude CLI is looked up in the Keychain, which needs the `USER` variable; a minimal worker environment without it failed in a live test | Credential storage differs per OS and is untested elsewhere |
| Orca terminal | `ORCA_TERMINAL_HANDLE` | ProductLab runs start only from an Orca terminal |

## Requirements that are portable

Python 3 with the `jsonschema` package, Git, the Claude Code CLI and the Codex CLI. See [installation.md](installation.md).

Contributions that verify or port another platform are welcome; see [../CONTRIBUTING.md](../CONTRIBUTING.md). Until verified, they are not claimed.
