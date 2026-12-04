# Known limitations

Stated plainly so you can decide whether the project fits your use. Items are facts about the current code unless marked otherwise.

## General

- **Pre-1.0.** Interfaces, file formats and commands can change.
- **Narrow validation.** The only live tests were on synthetic material (a test fixture for ProductLab, a small synthetic repository for ProductDev). There is no evidence about large or unusual codebases, and no benchmark against other tools.
- **"Certified" is internal** (pin, live test on a synthetic repository, deterministic checks). It is not a third-party certification. See [productdev.md](productdev.md#what-certified-means).
- **The owner role in the ProductDev live test was simulated** by the coordinating agent on a synthetic project.
- **Fixed models and plan tiers.** Model identifiers are constants; the engine requires a specific Claude plan tier and a ChatGPT login for Codex. See [supported-models.md](supported-models.md).
- **No quota preflight.** Usage limits are discovered when a call is refused; they are then checkpointed. Quota is checked by hand.
- **Personal-setup assumptions.** The engines were built on one macOS machine and assume that setup (Orca terminal for ProductLab, Homebrew paths in the Codex permission profile, a particular AliasMode install path). Expect adjustments elsewhere. See [platforms.md](platforms.md).
- **Certification is tied to exact files.** Editing a pinned file turns certification off until the engine is re-checked; for ProductLab that check consumes quota and needs the owner's authorization.

## ProductLab (alpha)

- Not a software-writing tool; no development phase.
- **The consultant skill is not professionally validated.** Offline tests do not measure answer quality; the live comparison was small, internal and partly read by its author. Whether the memory rule alone holds against a global "read the notes index first" instruction was not tested.
- The first real research run was not accepted by the gate and is kept as history. Capabilities such as technical research, software design and implementation are listed as not demonstrated.
- Only HTML and plain text sources pass the independent check; JSON APIs are rejected and some sites answer 403.
- A verified source proves reachability and the presence of a quotation, not truth.
- The reviewer's commercial-claims control was written for commercial research and was not generalized.
- Corrective passes are limited to the contested parts by instruction to the model, not by a mechanical check.
- Starting a run needs an Orca terminal.

## ProductDev Stable (beta)

- Levels S and M only. A new product is split into M increments by hand; there is no level L in Stable.
- The test sandbox uses `sandbox-exec` (macOS only, deprecated) and covers only approved verify commands. It closes the home folder (except listed toolchains), `/Volumes` and the state folder, not the rest of the system.
- The browser has no network isolation, no mobile or touch emulation (width only), and GPT cannot see screenshots. Native iOS, Android and desktop interfaces cannot be verified through it. Whether the AliasMode profile selection is per MCP connection is neither documented by AliasMode nor tested specifically. The browser runs outside the sandbox and the Dev profile keeps cookies and data between sessions.
- `referenced_not_included` only sees `.md` files named in the text; it does not judge whether context is sufficient. Secret scanning is pattern-based. The packet limit is 200,000 characters and the packet is never truncated.
- The Claude session that codes has a shell and write access: gates guard against mistakes, not tampering.
- Live evidence covers one synthetic project; the browser integration should be re-tested after any AliasMode update.
- The engine is located by path. If you move the checkout, set the home variable and re-link the skills.

## Experimental level L

Did not pass its live test. See `docs/experimental-level-l.md` on the `experimental` branch. Do not use it on real products.
