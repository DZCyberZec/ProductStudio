# Reuse before build

A working principle of the project, used in the code and recorded as a decision each time it applies.

## The rule

Before writing a component, look for an existing, maintained, license-compatible one. Then pick the smallest option that fully works:

1. **Reuse** something already in the codebase.
2. **Standard library or platform feature.**
3. **An existing dependency.** A new dependency needs a reason that survives the cost of installing, auditing and pinning it.
4. **Adapt** an external project, if it fits the problem and not just the topic.
5. **Build the minimum.**

Neither "build it ourselves" nor "buy it" is the default. Saving money, simplicity and caution do not win by principle, and neither do growth and novelty. Opportunity cost counts, and so does what has already been invested.

## How a decision is recorded

State the problem, the candidates examined and from what evidence (public metadata, documentation, or source read), and the choice with its reason. Say what would change the decision. Do not claim you reviewed code you did not read.

## Examples from this project

Evaluated on 2 December 2026 from public repository metadata, not by reading the sources:

| Candidate | Why it was not adopted |
|---|---|
| A repository-packing tool (TypeScript) | Packs a whole repository, not the diff of one increment; adds a Node dependency |
| A repository-ingestion library (Python) | Same mismatch: whole repository, not a diff |
| A tokenizer library | Vocabularies cannot be verified for the target model; needs network |
| A process-inspection library | C extension where `ps` and `lsof` suffice |

Result: a minimal build on `git`, `fnmatch`, `ps` and `lsof`, to be reconsidered if real packets keep exceeding the context window. For dependency ordering in the Experimental coordinator the standard library `graphlib` was used and no library was adopted.

The shared ProductLab core is itself reused: ProductDev imports it through one module and does not change it ([architecture.md](architecture.md)).
