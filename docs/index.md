# ProductStudio documentation

ProductStudio is an open source project by [CyberZec](https://cyberzec.it), licensed under Apache-2.0. This is the documentation of **v0.3.0-alpha.1** (ProductLab alpha with the strategic consultant skill; ProductDev Stable levels S and M unchanged). The experimental level L is documented on the `experimental` branch only.

| Topic | Page |
|---|---|
| What the pieces are and how they fit | [architecture.md](architecture.md) |
| Verified market and strategy research | [productlab.md](productlab.md) |
| Evaluation of professional quality (rubric, briefs, live plan; not executed) | [evaluation/RUBRIC.md](evaluation/RUBRIC.md) |
| Third-party projects reviewed for ProductLab (licenses, what was taken) | [THIRD_PARTY.md](THIRD_PARTY.md) |
| ProductLab engine internals (development) | [ARCHITECTURE-engine.md](ARCHITECTURE-engine.md), [ACQUISITION.md](ACQUISITION.md) |
| Product consulting and gated development | [productdev.md](productdev.md) |
| Getting it running | [installation.md](installation.md) |
| Parameters that exist in the code | [configuration.md](configuration.md) |
| Models, CLIs and accounts the code supports | [supported-models.md](supported-models.md) |
| Threat model, sandbox, privacy | [security.md](security.md) |
| Common problems | [troubleshooting.md](troubleshooting.md) |
| What does not work or is not validated | [limitations.md](limitations.md) |
| Operating systems | [platforms.md](platforms.md) |
| Reuse before build | [reuse-before-build.md](reuse-before-build.md) |
| Who decides what | [governance.md](governance.md) |
| Checkpoints and resuming | [checkpoints.md](checkpoints.md) |
| Worktrees (Stable behaviour) | [worktrees.md](worktrees.md) |
| Multi-agent work (Stable and Experimental) | [multi-agent.md](multi-agent.md) |

Examples: [../examples/](../examples/README.md). Changes: [../CHANGELOG.md](../CHANGELOG.md).

## Status in one table

| Component | Maturity | Meaning |
|---|---|---|
| ProductLab | Alpha | Certified internally on the private files it comes from; not runnable from a fresh public checkout in this release (see [productlab.md](productlab.md)) |
| ProductDev Stable (levels S and M) | Beta | Internally certified on a synthetic repository on the private files it comes from; `live_collaudo_passed` is `false` in this repository, see [productdev.md](productdev.md#what-certified-means) |
| ProductDev Experimental (level L) | Experimental Preview | Did **not** pass its live test. See `docs/experimental-level-l.md` on the `experimental` branch |

"Certified" always means an internal check performed by the project's own scripts, never a third-party certification.

## Disclaimer

ProductStudio is an independent project. It is not affiliated with, endorsed by or sponsored by OpenAI, Anthropic or Orca. Claude and Claude Code are trademarks of Anthropic. OpenAI, ChatGPT and Codex are trademarks of OpenAI. Orca and AliasMode belong to their respective owners. ProductStudio drives those tools through their official command-line interfaces and your own subscriptions; it does not bundle them.
