# Security and privacy

ProductStudio runs on your machine with your own subscriptions. It has no server and no telemetry of its own. This page states what it does to limit risk and, as importantly, what it does not.

## Reporting

Report vulnerabilities according to [../SECURITY.md](../SECURITY.md).

## Principles

- **Models propose, scripts decide.** Authority fields (IDs, hashes, identities, usage, test receipts, gate results) are assigned by scripts. Output is validated against JSON schemas that forbid extra properties.
- **Untrusted data stays data.** Web pages, repository content, quoted artifacts, browser snapshots and screenshots are passed as data. Instructions found in them must not be followed.
- **Least authority.** Models run through their official CLIs with tools off (research gets only read-only web tools), no MCP servers, network off for Codex, and a read-only filesystem profile.
- **No paid APIs.** Variables that would select an API billing path are removed from child processes. Authentication is checked before a call.
- **Proportionate checks.** More risk means more review (see [governance.md](governance.md)).

## What may leave the machine

Only to OpenAI through Codex (and to Anthropic through Claude): the consultation or review packet. For ProductDev it consists of the owner's recorded requests and decisions, optional dossier excerpts, chosen tracked files and, for reviews, the diff, final files, test logs and browser evidence. Controls:

- tracked, regular files at `HEAD` only; ignored and untracked files never appear;
- names matching sensitive patterns (`.env*`, `.npmrc`, `.netrc`, private keys, credentials and service-account files, Terraform state and similar) are refused;
- a pattern scan for private keys and common token formats (AWS, GitHub, Slack, Google, OpenAI-style keys, JWTs, credentials in URLs, key/secret/password assignments) refuses the **entire packet**; nothing is redacted or truncated;
- a level S diff touching risk paths is refused (authentication, payments, migrations, dependency manifests and similar).

The scan is pattern-based. It will miss secrets with unusual shapes and can flag harmless text. Do not rely on it as your only control.

## Test sandbox (macOS)

Approved test commands run under `sandbox-exec` with a minimal environment (`PATH`, `LANG`, a scratch `HOME` and `TMPDIR`), no network except localhost (unless `setup_network` was approved for the setup step), no read access to your home folder except listed toolchain locations, `/Volumes` or the state folder, and write access only to the worktree and a scratch folder. The worktree's `.git` is never writable. Without `sandbox-exec` the run fails closed. `sandbox-exec` is deprecated by Apple and the sandbox covers only the approved commands, not the rest of the system.

## ProductLab source handling

Sources must come from successful `WebFetch` calls, are re-fetched independently over HTTPS, and are rejected for private hosts, mixed DNS answers, credentials in URLs, non-public redirects, non-text responses and oversized bodies. Fetching is time-limited.

## Browser

Only an allow-list of tools of the browser helper is callable. Public mode is read-only. App mode is limited to declared localhost ports or authorized staging hosts and test data. There is **no network isolation**: a page can try to reach other addresses, including local services. Addresses are checked before and after, and local requests seen from public pages fail the final step, but detection is incomplete and happens after the request left. Never use real credentials or personal sessions in the browser profile.

## Known security limits

- The coordinating Claude session has a shell and write access. Gates protect against mistakes, not against someone who alters evidence. State, evidence and approvals recorded in chat are not tamper-proof.
- Dependency install scripts run with network when `setup_network` is true and can send what they read.
- Separation of GPT's opinion from the coordinator's synthesis depends on the skill's instructions.
- The call counter belongs to ProductDev; GPT also receives ProductLab's base instructions.
- A security change in an Experimental run makes the component critical and review blocking; this behaviour is Experimental.

## Privacy

Nothing is uploaded by ProductStudio itself. Data sent to providers is governed by their terms and your account settings. State is stored in plain files under `~/.productdev` (ProductDev, mode 0700 on the folder) and under the engine folder (`ops/runtime`, `projects/`). Treat those folders as sensitive: they contain your requests, decisions and review packets.
