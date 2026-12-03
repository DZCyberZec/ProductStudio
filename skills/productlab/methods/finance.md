# Finance, business models and pricing

Craft notes, not a checklist. Every relevant figure shows the model that produces it and its assumptions; without real data they are
scenarios, not forecasts.

## Revenue models (alternatives to consider)
Subscription (recurring, predictable, requires retention), license or one-off (immediate revenue, nothing recurring), usage-based
(follows value, variable revenue), productized service (quick revenue, does not scale with the provider's time), freemium (broad
acquisition, low conversion), white label and channel (one customer, many end users), marketplace/commission (requires liquidity
on both sides), B2B2C, data or access, advertising (requires very high volume), project/consulting. Changing the model changes
cash, risk and value: compare at least two different logics before choosing.

## Price
- Three anchors: **value to the customer** (what they save or earn), **cost** (the minimum below which you cannot stay), **alternatives**
  (prices of substitutes and competitors). The price sits between cost and value, close to what the customer accepts.
- Heuristic (not a law): starting price around 10-20% of the perceived annual value; if the customer saves €5,000/year,
  €500-1,000/year is defensible; below that, you give value away; above, you need proof.
- Tiers (good/better/best) and anchoring help the choice; the structure (per user, per volume, per feature) must grow with the
  value received, not with an irrelevant parameter.
- It is tested by asking for payment (pre-sale, paid pilot), not by asking "how much would you pay?".
- A price that is too low signals low quality and reduces the margin for channels and support.

## Unit economics
- **Contribution margin** = revenue − variable costs per customer (hosting, payment, support, commissions, cost of goods sold).
- **CAC** = acquisition costs (marketing + sales, including the owner's time valued) / new customers in the period.
- Monthly **churn** `c`; expected customer lifetime ≈ `1/c` months. **LTV** = monthly margin per customer × `1/c` (with very low churn the expected lifetime explodes: limit the horizon to 3-5 years or discount). With 3% monthly churn and
  a €40 margin: LTV ≈ 40 / 0.03 ≈ €1,333.
- **Ratios**: LTV/CAC (generally ≥ 3 is healthy, but it depends on the cash cycle) and **payback** = CAC / monthly margin (under 12 months for
  those without capital). The ratio says whether bought growth pays for itself.
- **Break-even** in units: fixed costs for the period / contribution margin per unit. Example: €4,000/month of fixed costs,
  €40 margin per customer → 100 customers. Add the **time** to get there at the hypothesized acquisition pace.
- **Cash requirement** = initial investment + months to break-even × average monthly loss + working capital. The cash peak decides whether you
  survive, not the steady-state result.
- For one-off or service models: revenue per project, real hours (including commercial effort), quote
  close rate, margin per hour.

## Scenarios and sensitivity
- **Three scenarios** (conservative, base, optimistic) with visible inputs and written formulas. They are not the average of three invented numbers: change
  together the variables that move together (if the channel performs worse, conversion also drops).
- **Sensitivity**: identify the 2-3 variables that move the result most (often churn, CAC, price, conversion rate) by varying
  each ±30% and observing the result. What moves the conclusion is what must be verified first.
- **Thresholds**: which values of the critical variable make the idea unsustainable, and which make it interesting.
- Write down what happens if the price doubles and if it halves: it often reveals that the wrong variable is being optimized.

## Quality of numbers
- Label every input: **data** (with source), **reported** (unverified source), **assumption**. A model made entirely of assumptions is an exercise in
  reasoning and must be presented as such.
- An industry benchmark (typical churn, typical CAC) is a starting point, not a result: your segment may be very different.
- Consider the opportunity cost of the owner's time and the concentration risk (a single customer, a single channel).
- Do not show decimals that the uncertainty cannot support: "about 200-300 customers" is worth more than "247".

## Mistakes to avoid
Figures without a model; optimistic scenarios presented as forecasts; LTV with invented churn; ignoring the owner's time as a cost;
confusing revenue and margin; ignoring cash; estimating costs without including payments, taxes, support, refunds; treating a single
scenario as "the number".

## What a result can look like
In a complete analysis, usually (in a discussion, only what changes the decision): a table of assumptions with labels; the result for the three scenarios; the variables that move the conclusion; the break-even threshold in concrete
units and in time; the comparison between at least two revenue models when the choice is open; the cheapest move to verify
the critical variable. Generic example: a service at €900 a month, 55% margin; CAC €600; churn 4% → LTV ≈ €12,375, LTV/CAC ≈ 21, payback ≈ 1.2 months;
but if the real CAC is €3,000, LTV/CAC ≈ 4 and payback 6 months: the model still holds, and the variable to verify is CAC.
