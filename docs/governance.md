# Governance

ProductStudio separates six concerns so that no single actor, human or model, can both produce and approve the same thing.

| Concern | Who does it | What stops it from being skipped |
|---|---|---|
| 1. Developing the code | The coordinating Claude session, in a dedicated worktree | The run only accepts commits that descend from the approved base |
| 2. Deterministic checks | Scripts: approved test commands in a sandbox, schema validation, hash checks, call and correction counters | Results are logs with exit codes and hashes written by the script, not statements by a model |
| 3. Independent review | A different model (Codex/GPT) that receives the original request, criteria, diff and evidence, and cannot edit the work | The reviewer must quote exact text from the artifact; a quote that is not found is a gate error. The reviewer and the author are distinct identities |
| 4. Owner approval | The owner | One approval of the SPEC or briefing, bound to a code derived from its content. A changed SPEC is a new run |
| 5. Delivery | A document (`DELIVERY.md` or `REPORT.md`) stating status, findings, what was not tested and the steps to try it | Status is never beautified: `delivered_not_approved` is printed as NOT APPROVED |
| 6. Publication | The owner, as a separate request | Merge, push, deploy, publication, purchases and outbound messages are never performed by the engines |

## Rules that the code enforces

- The original mandate and approved criteria prevail over summaries. They are hashed and stored; a reviewer's disagreement cannot change them.
- An `ACCEPT` recommendation is not a pass. The gate checks the whole review.
- At most two automatic corrections after the first attempt. If blocks remain, the run stops and delivers the state, with an explicit "not approved".
- An outcome-uncertain call is never resent automatically.
- No paid API, no change of model or account, no automatic fallback.
- Tests count only if a command actually ran, with its exit code, linked to the reviewed revision. A test that did not run is not a passed test.

## Rules that depend on instructions

Some rules live in the skill text and are followed by the coordinating model, not enforced mechanically: keeping GPT's opinion distinct from Claude's synthesis, not changing the engine during a project, asking before widening scope, and limiting a correction to the contested parts. They are weaker guarantees than the gates above.

## Facts, estimates, hypotheses, missing data

Outputs distinguish verified facts, estimates (with the basis), hypotheses and missing data, and separate a function that is designed, implemented, tested and operational: a document describing a function proves only the first. Where sources conflict, owner-confirmed information prevails and, among equals, the most recent; the conflict is reported when it changes a conclusion.

## Authorizations

Per project and scope (`consult`, `dossier`, `develop`, `staging`), recorded once, bound to the repository. See [productdev.md](productdev.md). A grant never covers publication or spending.

## Proportionate checks

Level S is a light path for a circumscribed fix. Level M adds a planning consultation and a security consideration, and a diff that touches risk paths is refused at level S. More risk means more review, never less. (Quality profiles that tune this further exist only in the Experimental branch.)
