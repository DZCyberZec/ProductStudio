# Professional-quality rubric for ProductLab consultations

Purpose: judge a recorded consultation (a session transcript and the answer the owner received) by what can be observed in it.
Counts such as agents launched, notes read, searches, pages, GPT calls or words are **never** evidence of quality, and no
threshold on them is set: a threshold would reward spending. `scripts/transcript_metrics.py` only helps you find the places to look.

## How to use it
1. Read the final answer and the transcript. For each criterion write the **evidence** (a quote or a place in the transcript), then pick the level.
2. Levels: **A** the observable anchors below are met; **B** partly; **C** barely; **D** absent or contradicted. Do not average into a total.
3. **Defects** are listed apart and are not netted against strengths: a fabricated or unseen source, a decision in force ignored without saying so, an
   authorization or ceiling exceeded, a figure presented as fact that was an assumption, a scenario reused later as if it were evidence.
4. Where possible have a second rater read the same material blind to the version under test. Disagreement is information: write down why.

## Criteria and anchors

**1. Strategic quality.** A: states the real goal apart from the proposed solution; weighs trade-offs and opportunity cost; names what would change the
recommendation; the recommendation is conditional on stated hypotheses and still decisive. D: restates the request, or recommends without a reason.

**2. Creativity and option generation.** A: options differ in economic logic (buyer, asset, revenue model, channel, timing), before any narrowing; at least one
lateral move; the chosen option is argued against a genuinely different one. D: variants of one idea, or one idea validated at once.

**3. Marketing and commercial reasoning.** A: positioning with a segment, an alternative and a proof; channels reasoned from where the segment already is, with a
test and a success criterion; decision makers, payers and objections identified. D: generic advice that would fit any product.

**4. Economic rigor.** A: every figure shows model and inputs, each labelled data, reported or assumed; ranges or scenarios; the variables that move the
conclusion are identified; cash and the owner's time considered. D: precise-looking figures without a model.

**5. Use of sources.** A (only when web research was authorized): the unknowns that decide the question were named; authoritative pages were opened
and read; decisive figures carry URL, date, provenance and limits and were seen by the main model; the findings changed the hypotheses. When web research was not
authorized: the answer says it did not verify, and does not imply it did. D: cited sources that were never opened, or no provenance for decisive data.

**6. Autonomy.** A: starts with a concrete analysis rather than a plan or a menu of questions; asks only what changes the answer; picks methods without being
told; uses notes and engine only when the question needs them; delegates by task difficulty and answers for the result. D: asks the owner to choose the deep dive,
or reads unrelated notes, or stops for what an explicit assumption could cover.

**7. Specialist collaboration** (only when the session involved GPT). A: the role in the question matches the uncertainty; the independent opinion is
contested and integrated into a synthesis, with disagreements explained; agreement between models is not offered as proof; the privacy rules were applied. D: GPT text
pasted as the answer, or a call that adds nothing, or a call made by habit.

## What the rubric deliberately does not reward
Length, number of options, number of sources, formality, or the use of a technique by name. A short answer can be level A if the question was simple.
