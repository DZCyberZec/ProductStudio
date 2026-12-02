# Security Policy

## Supported versions

ProductStudio is pre-1.0. Only the latest tagged release and the `main` branch receive security fixes.

## Reporting a vulnerability

Please do not open a public issue for a security problem.

Report it privately through GitHub Security Advisories: use the "Report a vulnerability" button in the Security tab of this repository.

If the button is not available, open a minimal public issue that says only that you have a security report, without any detail, and a maintainer will arrange a private channel.

Include the affected version or commit, steps to reproduce, and the impact you observed. Never include real credentials in a report. We aim to acknowledge a report within 7 days; this is a target, not a guarantee.

## Scope

In scope:

- Execution of the CLIs and of the model workers launched by them (command construction, argument and path handling, injection).
- The test and verification sandbox (escapes, unintended file or network access).
- Handling of secrets (leaks into logs, evidence files or prompts; the pattern-based secret scan).
- Source fetching (SSRF, redirects to private hosts, credentials in URLs).

Out of scope:

- Vulnerabilities in the third-party tools and models the project drives (report those upstream).
- Findings that need an attacker who already controls the local machine or the operator's account.
- The documented limits listed in `dev/README.md`.
