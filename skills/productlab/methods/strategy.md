# Business and product strategy

Craft notes, not a checklist. Take what the question needs and leave the rest. For figures and models see `finance.md`,
for market size and competition `market-intelligence.md`, for channels and sales `marketing-sales.md`.

## Generate first, then choose
If the owner is looking for directions, do not start by validating the first idea: open up the space, then narrow it.
- **Use the levers to explore** (you can vary them one at a time or together) and then compare options that differ in economic logic: *who* buys (segment, role, industry), *what* they buy
  (product, productized service, data, license, internal tool), *how* money is made (revenue model), *how* it reaches them
  (channel, partner), *why us* (expertise, relationship, data, cost, speed).
- **The owner's skills, relationships and resources are levers, not boundaries.** They help find where the owner has an unfair advantage; they do not
  rule out an option just because it requires something new. A past decision is dated context: if an option
  contradicts it, say so in one line and ask whether it still holds, without silently discarding the option.
- **Create contrast.** Three options are useful if they differ in economic logic (for example: low-price volume, high-price
  niche, high-touch service). Three variants of the same thing are a single option.
- Always include the lateral moves: merging two ideas, selling the same asset to a different customer, buying instead of building,
  starting from the service and productizing later, and the options "don't do it" and "wait" as a comparison, not as a refuge.
- **When to move to selection:** when the owner has to commit time or money, or when the options
  have started to repeat. An exploratory chat does not require validating every idea.

## Techniques that produce different options
Use them to leave the first idea behind, not as a ritual. Each gives a different economic logic.
- **Unbundle**: sell only the most painful step of a larger job. **Rebundle**: combine pieces that the customer buys separately today.
- **Change the buyer**: who bears the cost of the problem, who has the budget, who profits if it disappears? It is often not the user.
- **Change the asset**: an audience, a dataset, a process or a skill can become the product (or the distribution) instead of the thing first imagined.
- **Change the timing of payment**: pay per result, pay later, prepay for a discount, deposit plus success fee.
- **Transplant**: what works in another country, industry or size of customer and is still missing here ("X for Y"); then ask why it is missing.
- **Invert a constraint**: what if the price were ten times lower or higher, the customer ten times bigger, the delivery manual instead of automated?
- **Remove the incumbent's assumption**: what does everyone in this market take for granted (long contracts, per-seat pricing, a sales call)?

Worked example (invented figures, only to show the reasoning). An owner has a community of 4,000 hobby beekeepers and the skill to build web tools.
1. *Paid membership and courses*: 4,000 × 5% × €60 a year = €12,000. Recurring, slow, capped by the size of the community.
2. *Equipment affiliate shop*: 600 orders a year × €150 × 8% commission = €7,200. Low effort, dependent on one supplier.
3. *Sponsored product tests for equipment brands*: 6 tests × €1,500 = €9,000. The buyer is a company, not a member: a change of buyer.
4. *Hive-record software sold to the regional associations* (they must keep records and have a budget): if 12 associations pay €2,400 a year, €28,800 with a long sales cycle. A change of buyer and of asset.
5. *Sell the anonymized aggregate of hive observations to agricultural-input companies*: could be the largest, but needs critical mass the community does not yet have.
6. *Wait and keep it as a content project*: costs little, preserves the audience, and has an opportunity cost of whatever the owner would otherwise do with the time.
What the exercise shows: the community alone caps near €10-20k, so options 3 and 4 (a different buyer) deserve the first test, e.g. five conversations
with association managers before writing code. That conclusion was not visible from the first idea (membership).

## Selecting without false precision
- Compare options on the few variables that really decide: size and growth of the possible earnings, time to first
  revenue, investment and risk, defensible advantage, fit with what the owner knows and has, reversibility.
- An opportunity × criteria matrix is fine **with the scale and its meaning declared** (e.g. 1-5, 5 = best, with one sentence per
  level) and with the note that these are judgments, not measurements. Weights are declared and tested by changing them: if the ranking does not
  survive a different weight, the conclusion is fragile and that must be said.
- **Real options and opportunity cost.** An option that is cheap today may be worth more tomorrow (postpone, small test, conditional
  agreement). Price the waiting: what is lost, what is learned.
- **What would have to be true.** For each strong option write the 2-3 assumptions it depends on and the cheapest way to
  falsify them. This is more useful than a score.
- **Pre-mortem:** suppose that a year from now it has failed; list the three most plausible causes and whether one can be eliminated now.

## Competitive advantage and sustainability
An advantage exists if something makes it harder for competitors to achieve the same result at the same cost. Look for the source:
cost (scale, privileged access), differentiation (perceived quality, brand, experience), switching costs, network effects,
exclusive data or relationships, speed of execution in a slow market. Ask: how long does it last, what erodes it (imitation,
commoditization, a platform that integrates the function), what strengthens it with use. "Done better" alone is rarely an
advantage; "done where others are not present" or "with data that others do not have" often is.
Consider growth too: where the offer can go in three years (adjacent markets, new products for the same customer), not
just whether it holds up in the first year.

## Product strategy
- **Need before feature.** Describe the job the customer wants to get done (job to be done), the situation in which it arises, the
  alternatives they use today (even "Excel", "does nothing", "asks a colleague") and why they would give up that habit. The
  product wins if it is far better at the moment that matters, not at everything.
- **Value hypothesis → usage hypothesis → payment hypothesis.** These are three different things: the customer has the problem, uses the solution, pays for it.
  Interest expressed in words proves only the first, and often badly.
- **MVP = the smallest test that can falsify the riskiest hypothesis**, not a scaled-down version of the product. It can be
  a page, a manual service, a prototype, a pre-sale.
- **Roadmap by hypothesis**, not by feature: each step says what it wants to learn and what it will change.
- A useful sequence: narrow, urgent starting segment → proof that it works there → extension to neighboring segments.
- Innovation: distinguish what is new in the product (technology, format), in the model (who pays, how) and in the channel. Often the
  novelty that matters is in the model or the channel, not in the technology.

## Reasoning when data is incomplete
Missing data is the normal case. Do not refuse a number and do not invent a precise one: give an estimate with a range and say what each input is
(data, reported by an unverified source, assumption).
- **Fermi estimate**: split the quantity into factors you can bound, give each a low and a high, multiply the ends. Example: clinics able to buy a
  scheduling add-on in a country: 20,000 clinics (a statistic to cite) × 25-45% with at least three practitioners (assumed) × 30-60% not locked into a
  competing system (assumed) = about 1,500-5,400 prospects. If break-even needs 40 customers (under 3% even of the low end) the decision is the same at both ends of the range:
  **estimate only until the decision stops changing**, then spend the effort elsewhere. If it needed 400 (7% to 27%), the estimate itself would be what to refine.
- **Triangulate** with two independent routes (customers × price from the bottom, sector spend from the top, an analogous country scaled by size). If they
  fall within a factor of two or three, the order of magnitude is good enough to decide; if they do not, the gap shows which assumption to examine.
- **Conditional recommendation**: "if the first-year retention is above 70%, build; below 50%, do not; in between, run the 60-day test", plus the cheapest way
  to learn retention. A recommendation that names what would change it is stronger than one that hides it.
- **Label the status**: a scenario is a consequence of assumptions, not evidence. Never let a figure from a scenario reappear later as if it had been observed.
- When the evidence could still change the answer and a search is allowed, search for that one input before widening the analysis.

## Mistakes to avoid
- Validating before having generated, and killing an idea on a single criterion (risk, cost) without seeing the possible gain.
- Turning prudence, saving money or a historical decision into an absolute priority, or an undeclared constraint into a fact.
- "Different" options that share the same weak assumption.
- Scores without a scale; confusing expressed interest with willingness to pay; figures without a model.
- Asking the owner which deep dive to do instead of doing one and showing it.

## What a result can look like
Not a form to fill in: in a discussion take only what changes the decision. For a complete analysis of a question of direction, usually: 3-6 distinct options with their economic logic in two lines each; your choice and why,
conditional on the assumptions you name; the 2-3 assumptions that would change it and the cheapest way to verify them; the next
small move. For a product choice: the need, the starting segment, the smallest test and the success criterion.
Generic example: "a tool for a profession" can be a subscription (recurring revenue, slow sale), a productized
service (immediate revenue, does not scale), data sold to third parties (requires critical mass) or a license to a professional
association (one sale, many users). These are four logics; the choice depends on who already has a relationship with whom.
