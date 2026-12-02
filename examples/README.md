# Examples

Small, synthetic, reproducible examples for the Stable release. Nothing here is a commercial result, a benchmark or a customer case.

| Example | Component | What you can reproduce without calling any model | What needs your own subscriptions |
|---|---|---|---|
| [01-market-research-productlab](01-market-research-productlab/) | ProductLab (alpha) | Create and inspect the project from `briefing.json` | The research run itself |
| [02-strategic-evaluation-productlab](02-strategic-evaluation-productlab/) | ProductLab (alpha) | Create and inspect the project from `briefing.json` | The research run itself |
| [03-productdev-bugfix](03-productdev-bugfix/) | ProductDev Stable (beta) | Build the fixture repository, run the tests, run `verify` on the baseline and on the fix | The independent `review` step |

Rules used in this folder:

- Files named `ILLUSTRATIVE-*` are hand-written to show the shape of an output. They are marked `ILLUSTRATIVE SAMPLE OUTPUT, hand-written, not from a real run`. Do not read them as evidence of quality.
- No example uses personal data, credentials or a real company.
- Every command shown was checked against the code of this repository. The commands that call a model were not executed for these examples.

Experimental level L has its own example, published on the `experimental` branch only.
