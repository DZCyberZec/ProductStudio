# ProductDev

`/productdev` skill: [SKILL.md](../skills/productdev/SKILL.md). State directory: `~/.productdev` (override with `PRODUCTDEV_STATE`, used by the tests).

| Part | File |
|---|---|
| Single interface to `ops/` | `core.py` |
| Output, test sandbox and test server | `safety.py` |
| Context, consultations, runs, review | `productdev.py` |
| Method and roles of the consulted model | `prompts/`, `schemas/consult.json` |
| AliasMode browser | `browser.py`; external configuration in `~/.productdev/browser.json` |

## Tests (deterministic, no model calls)

    cd dev && python3 -B -m unittest test_productdev test_context test_browser
    python3 productdev.py pin          # only after green tests
    python3 productdev.py doctor

The pin covers the ProductDev files (code, schemas, prompts, skill) and the core files it uses (`core.CORE_FILES`). `doctor` lists every difference from the certified ProductLab core in `productlab_files_changed`. A live collaudo (run with a real model) proves only the pin written in it: after any change `live_collaudo_passed` goes back to `false` until the live run is repeated.

Browser tests use a fake MCP server. After an AliasMode update, repeat the live checks (profile, public page, local interface, screenshot).

## Browser

The ProductLab research profile is reserved (`browser.RESERVED_PROFILES`). `browser.py` drives `aliasmode-mcp` from a script: the agent does not receive the 53 MCP tools and the server must not be registered as an MCP server. Allowed tools: `ALLOWED_TOOLS`.

## Known limits

- The browser does not isolate the network: on AliasMode Firefox 0.1.0-beta.77, request interception (`route`) closes the browser. A page can reach local services, including the AliasMode API. Opened addresses are checked before and after; local requests seen from public pages fail the final step, but detection is incomplete and happens after the request has been sent. In app mode there is no block on outbound requests.
- Navigation commands do not name the profile: they act on the profile selected in the MCP connection opened by ProductDev. That the selection is separate per connection is neither documented by AliasMode nor specifically tested.
- No mobile or touch emulation (width only). The consulted model does not see screenshots. The browser runs outside the sandbox and the Dev profile keeps cookies and data between sessions. AliasMode keeps its own copy of screenshots.
- Native interfaces (iOS, Android, desktop) cannot be verified from the browser.
- Level L is not implemented: split work into M increments.
- The coordinating session has shell and write access: state, evidence and approvals given in chat are not tamper-proof. The separation of opinions in the synthesis relies on the skill instructions.
- The sandbox (`sandbox-exec`, macOS only, deprecated) covers only the `verify` commands, including the test server. It closes the home directory (except `safety.HOME_TOOLCHAINS`), `/Volumes` and state, not the rest of the system.
- `referenced_not_included` only looks at `.md` files cited by name; it does not judge whether the context is sufficient. Secret scanning is pattern-based. Maximum package 200,000 characters, never truncated (only the tail in logs).
- The call counter belongs to ProductDev; the consulted model also receives the ProductLab base instructions (`ops/agent-instructions.md`).
- If you move the engine, set `PRODUCTDEV_HOME` and re-link the skill.
