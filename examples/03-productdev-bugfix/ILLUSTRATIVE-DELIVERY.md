> ILLUSTRATIVE SAMPLE OUTPUT, hand-written, not from a real run.
> It follows the structure that `deliver()` writes, but the review verdict below was not produced by a model.

# Delivery calc-demo r-001

Outcome: **completed** (illustrative)

## Original request
add() returns the wrong result. Fix it without changing the public API.

## Criteria
- C0: passed. No regression or security flaw introduced.
- C1: passed. add(2, 3) returns 5 and add(-2, -3) returns -5.
- C2: passed. calc.add keeps its name and signature.
- C3: passed. Existing tests pass; none weakened or removed.

## Open findings
- none

## Tests run on the final commit
- `python3 -m unittest discover -s tests -t .` exit 0

Interface not verified in the browser (SPEC without ui).

Corrections: 0/2. Merge, push, deploy and publication were not performed. The owner's own test remains.
