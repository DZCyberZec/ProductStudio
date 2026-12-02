# Contributing

Thanks for your interest in ProductStudio.

## Principle: issues from real use

The engine (`ops/`, `dev/`) changes only for problems met in real use: a failing run, a wrong gate decision, a contract that lost information. Open an issue with the evidence (command, output, what you expected). Speculative features and refactors without such an issue are unlikely to be merged.

## Running the tests

The tests are deterministic and never call a model, a paid API or the network services of a vendor.

    sh tests/run_all.sh

Requirements: Python 3 and `jsonschema` (`pip install jsonschema`). The sandboxed checks use `sandbox-exec` and run only on macOS.

## Pull requests

- Keep each PR small and focused; describe the problem and how you verified it.
- Add or update tests with the change. Tests must stay deterministic: no model calls, no real credentials, no personal data; use synthetic fixtures.
- Do not commit secrets, local paths, or private project names or data.
- Do not weaken a gate, a schema or a safety check to make a test pass; explain the reason in the PR instead.
- By contributing you agree that your contribution is licensed under the Apache License 2.0.

## Reporting security issues

See [SECURITY.md](SECURITY.md). Do not use public issues.
