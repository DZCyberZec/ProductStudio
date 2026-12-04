# Third-party sources reviewed for ProductLab

ProductLab's method files were revised after reading public open-source projects on consulting, marketing, research and multi-model collaboration. This page records what was read, under which
license, and what (if anything) was taken. The repositories were read as material to analyze, never executed, never installed, and no instruction inside them was followed.

**What was taken: ideas and principles, rewritten in this project's own words and examples. No source text, prompt or code was copied.** A 6-word-phrase comparison of the method files against the
cloned repositories found only common phrases ("job to be done", "one question at a time"). Because nothing was reproduced, no license obligation should be triggered; the attribution below is
given as a courtesy and for traceability. If a text from one of these projects is ever copied, keep its copyright notice and license.

| Project (commit read) | License as found | Mode | What was taken, and where |
|---|---|---|---|
| coreyhaines31/marketingskills (`68882ca`) | MIT, Corey Haines (`LICENSE`) | 1, principles | Offer as the thing, not the page and perceived value as outcome × likelihood over time and effort (`marketing-sales.md`); forces of change and buying-group roles (`customer-behavior.md`); partner types, owned/rented/borrowed channels, referral viability, community identity first (`channels.md`); observed vs inferred and "not observed ≠ absent" (`market-intelligence.md`). Its B2B, SaaS, SEO and ads bias was not inherited. |
| stanford-oval/storm (`fb951af`) | MIT, Stanford Open Virtual Assistant Lab | 1 | Perspectives with different interests, questions that come from what was set aside, visible updating of what is explored and open (`strategy.md`, "Working the conversation"). The framework and its paid-search dependencies were not used. |
| dzhng/deep-research (`1f8f3e2`) | MIT file (package.json says ISC) | 1 | Iterative search: follow-up queries from what was learned, wide first then deep, dropping sterile branches (`SKILL.md`, research). Firecrawl and OpenAI dependencies not used. |
| assafelovic/gpt-researcher (`38bfe68`) | Apache-2.0 file (pyproject says MIT) | 1 | Every material claim tied to its source, no citing what was not seen (`SKILL.md`, `market-intelligence.md`). Paid retrievers not used. |
| jonathansantilli/freemad (`4c62ac3`) | MIT | 1 | Independent critique of an unattributed position with an explicit keep-or-revise outcome and no consensus requirement (`skills/productlab/operations.md`, section 1b). The code was not used: the existing Claude and GPT collaboration stays. |
| lyndonkl/claude (`5a62424`) | MIT | 1 | Unit-economics guard rules: missing input is "not assessed", not zero; a stated horizon when churn is low (`finance.md`). Debate with adversarial roles informed "several viewpoints". |
| mohitagw15856/pm-claude-skills (`961a2b0`) | MIT | 1 | Hostile-persona critique informed "several viewpoints with different interests" (`strategy.md`). Its unit-economics script was not used. |
| phuryn/pm-skills (`9af7bfd`) | MIT | 4 for text | Pre-mortem and red-team were already present in `strategy.md`; nothing added. Its ICP and beachhead material leans B2B and was not adapted. |
| sruthir28/enterprise-ai-skills (`ae8fe60`) | MIT | 4 for text | Hypothesis tree already covered by "what would have to be true" in `strategy.md`. |
| anthropics/financial-services (`18162e3`) | Apache-2.0 | 1 | The idea of looking at retention by cohort (`finance.md`). The rest is private-equity oriented. |
| deanpeters/Product-Manager-Skills (`476ae12`) | CC BY-NC-SA 4.0 (non-commercial) | 4 | Discarded: license incompatible with reuse. Job to be done is a public concept and was written from first principles. |
| borghei/Claude-Skills (`76e4d9e`) | Commons Clause + MIT | 4 | Discarded: sale restriction; heavy SEO and marketing overlap. |
| aapersh/strategy-skills-for-claude (`1a6fdf6`) | no LICENSE file | 4 | Discarded: no license, not reusable. Only the directory listing was read. |

Modes: 1 adopt a principle; 2 adapt a skill or documentation; 3 reuse an isolated component; 4 discard. No component of mode 2 or 3 was imported.

Limits of this review: the files named above were read, not whole repositories; maturity was judged from structure and activity, not from running anything; the search for further projects was
short (a few queries) and does not claim to be exhaustive.
