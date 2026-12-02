# Supported models, CLIs and accounts

Only what the code declares. Nothing else is promised.

## Command-line tools

| Tool | How it is called | Used for |
|---|---|---|
| Codex CLI (`codex`) | `codex exec` with `--ignore-user-config`, `--ephemeral`, `--json`, an explicit `--model`, `forced_login_method="chatgpt"`, a read-only permission profile, network off, web search disabled, shell tool and plugins off, and `--output-schema` | Strategy, plan, independent review |
| Claude CLI (`claude`) | `claude --print` with an explicit `--model` and `--effort`, `--restricted`, `forceLoginMethod: claudeai`, no MCP servers, no slash commands, `--json-schema` for structured output; for research only `WebSearch` and `WebFetch` are allowed | ProductLab research and execution |
| `claude-cli` worker backend | **Experimental only.** `claude -p` with restricted tools | Level L workers |

## Models named in the code

| Role | Model identifier in code |
|---|---|
| Codex roles | `gpt-6.2-astra`, reasoning effort `high` |
| Claude roles | alias `sonnet`, effort `medium` |

The identifiers are constants. Whether they are available to your account is up to the providers. If a provider renames or retires one, the call fails and nothing falls back to another model.

## Accounts

`bridge.authenticate()` checks, before any call:

- `claude auth status` reports a logged-in `claude.ai` account whose plan tier is `max_5x`. Any other plan tier is rejected with "Claude Max 5x not verified". This is a hard check in the code, so other Claude plans do not work without modifying the engine.
- `codex login status` reports a ChatGPT login.

No paid API key is used: the relevant environment variables are removed from child processes. Credentials are never read or printed by the engine; the CLIs keep their own login state.

## Not supported

Direct API calls to any provider, other CLIs, other providers, model fallback, automatic account switching. Orca's orchestration is used only by the installation fixtures of ProductLab; ProductDev does not call it. A `codex-cli` worker backend exists in the Experimental code but is refused for the `product worker` command.

## Orca and AliasMode

Orca (the terminal and worktree manager) is required to *launch* ProductLab runs (`ORCA_TERMINAL_HANDLE`). AliasMode is an optional macOS browser used only by ProductDev's browser checks. Both are third-party products with no affiliation to this project; see the disclaimer in [index.md](index.md).
