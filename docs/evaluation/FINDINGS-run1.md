# Findings from the first live evaluation (three runs, `productlab-next`)

Source: two Claude Code session logs analyzed with `scripts/transcript_metrics.py`, and the receipts and answers of two GPT consultations in the engine's state. No run was repeated and no new model call was
made. The prompts and answers contain the owner's test requests and are **not** copied here; only the observations, tagged as *verified* (seen in a log, a receipt or an answer) or *reported* (stated by the
assistant in its own account, not checked against a source).

## What was verified
- Both sessions loaded the new skill (`priorities_section` true, old method section false).
- Research run (consumer and professional market of one sector): 21 `WebSearch` calls in the main log and the assistant's own count of 22; no page opened in the main log; pages were fetched by three subagents.
  Of 13 URLs cited in the final answer, 12 were never fetched (*verified*: `urls_not_fetched`). The answer itself says that most of its content came from search-result summaries. The official text of the
  decisive regulation was not readable (an empty page, an access block, a PDF with the wrong document). The assistant stopped searching at that point, with about half the search ceiling unused, and asked the owner
  to open the text and make about ten phone calls. It scored the consumer option out ("no data found on willingness to pay") and sized the preferred option only by the revenue needed.
- Discussion run: the first answer was already substantive but leaned to B2B with a table of assumptions that favored B2B (B2B margin 80%, churn 2%, a €200 plan against a €8 consumer plan), added five
  invented qualifying criteria, among them a paid pilot within 90 days, and ended with questions to the owner.
- Consultation run: two GPT turns, both completed, receipts present (`api_spend_usd` 0, explicit model and effort, no fallback). The brief was rejected twice before the first call because list values were
  given in text fields; the assistant removed fields (losing content) until it passed. The final synthesis developed four of the opportunities and was limited to short-term purchase tests.

## Causes found in the instructions
- Worked examples and "what a result can look like" ended in a small test and a pilot with a time limit; the beachhead was narrow by default; "one or two channels at launch"; pre-mortem and falsification test
  presented as the way to select. The assistant copied the shape.
- No method covered building a commercial channel without a network, consumer behavior, price perception, brand or retention, so those were reduced to "needs contacts".
- Economic examples compared options with different discipline.
- Research rules had no handling for an inaccessible source or for absence of evidence.
- The brief format did not state field types.

## What changed
See `CHANGELOG.md` (0.3.0, professional revision) and `docs/THIRD_PARTY.md`. This is a change to instructions and examples, validated only by offline tests. Whether it improves live answers has not been shown.
