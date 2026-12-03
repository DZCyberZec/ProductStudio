# Finance, business models and pricing

Craft notes, not a checklist. Every relevant figure shows its model and assumptions; without real data they are scenarios, not forecasts.

## Revenue models (alternatives to consider)
Subscription (needs retention), license or one-off (nothing recurring), usage-based, productized service (does not scale with the provider's time),
freemium, white label and channel, marketplace/commission (needs liquidity), B2B2C, data or access, advertising (needs volume), consulting.
Changing the model changes cash, risk and value: compare two different logics before choosing, none a default.

## Price
- Three anchors: **value to the customer** (what they save or earn), **cost** (the floor), **alternatives** (substitutes and
  competitors). The price sits between cost and value, close to what the customer accepts.
- Heuristic (not a law): starting price around 10-20% of the perceived annual value; if the customer saves €5,000/year,
  €500-1,000/year is defensible; below that you give value away, above you need proof.
- It is tested by asking for payment (pre-sale, paid pilot), not by asking "how much would you pay?". A price too low leaves no margin for channels and support.

Worked pricing example (invented figures). A tool saves a customer 6 hours a month at €30 an hour: €180 a month, €2,160 a year. The heuristic gives €216-432 a year
(€18-36 a month); a competitor charges €25 and the cost floor is €6 a month. Two prices are worth testing, €29 and €19, by asking ten prospects each to pay. €29 brings more revenue than €19 if its conversion is at least 19 / 29 ≈ 66% of the conversion at €19, and more contribution margin (after the €6 floor) if at least 13 / 23 ≈ 57%. Ten prospects per price show a direction, not a difference of that size: repeat before trusting it.

## Unit economics
Keep four things apart: **revenue** (what the customer pays), **contribution margin** (revenue minus variable costs per customer:
hosting, support, payment fees, commissions, intermediary or platform take rate), **profit** (after fixed costs and the owner's valued time) and **cash** (timing:
money goes out for acquisition before it comes back). A service at €900 with €350 of delivery cost and fees has a contribution margin of about 61%
and may still lose money until volume covers fixed costs.
- **Intermediaries.** If sales pass through a store, marketplace, reseller or payment platform, their take rate sits inside the margin and their rules
  (price, visibility, access to the customer, the right to change terms) are a dependency. Write the share and the dependency.
- **CAC per channel.** Acquisition cost = marketing + sales + the owner's time valued, divided by new customers, and differs by channel: direct sales,
  paid ads, partners, organic or referral. A single average CAC hides the choice. Without a measured cost, the channel's CAC is "not evaluated", never zero or a convenient guess.
- **Retention by cohort.** A cohort is the customers acquired in the same period, followed month by month. Average churn mixes early leavers with loyal customers;
  look at the curve per cohort. Lifetime ≈ `1/c` only holds for constant churn, and with very low churn it explodes: state the horizon (for example 36 months) and compute inside it.
- **LTV** = margin per month × expected months inside the horizon. **Payback** = months of cumulative margin, after churn, to recover CAC.
- **LTV/CAC and payback are references, not thresholds.** "3" or "12 months" came from particular businesses; what counts is how long cash stays out, how much
  capital you have and which horizon you stated.
- **Break-even** in units: fixed costs / margin per unit (€4,000 a month, €40 → 100 customers).
- **Capital and sustainability of growth.** Cash requirement = initial investment + months to break-even × average monthly loss + working capital. Growth bought
  with acquisition spend consumes cash before it pays back: faster growth can deepen the cash trough.
- **Opportunity cost.** What the owner's time and capital would earn elsewhere is a cost.
- **Services and projects.** Revenue per project, real hours (including selling, rework and support), quote close rate and margin per hour; capacity, not demand, is often the limit.
- **Guard rules.** A missing input is "not evaluated", not zero. Use the same unit throughout (per month or per year, net or gross of VAT, per customer or per account). A figure
  without its formula is not shown.

## Comparing scenarios on equal terms
A comparison is fair only if every option gets the same discipline: same fields (price, contribution margin after variable costs and take rate, CAC for a realistic channel,
retention, capital and time) and the same horizon. Generous numbers for the favourite decide the answer before the analysis.

Worked example (all figures invented; undiscounted, 36-month horizon, fixed costs excluded). Lifetime factor with constant monthly churn `c` = (1 − (1 − c)^36) / c.
- **A, B2B with direct sales:** €200 a month, variable costs 15% → margin €170; churn 2% → factor 25.8; LTV = 170 × 25.8 ≈ €4,393; CAC €3,000; net per customer ≈ €1,393;
  payback with churn ≈ 22 months. Net per €1 of acquisition spend: 1,393 / 3,000 ≈ 0.46.
- **B, consumer through an app store:** €8 a month, store take rate 15% (€1.20), support and hosting €0.80 → margin €6; churn 8% → factor 11.9; LTV ≈ €71.
  - B-paid (ads, CAC €60): net ≈ €11; payback ≈ 20 months; net per €1 ≈ 0.19.
  - B-partner (distribution through a partner or organic referral, CAC €15): net ≈ €56; payback ≈ 3 months; net per €1 ≈ 3.75.
With €60,000 for acquisition: A buys 20 customers (≈ €27.9k net), B-paid buys 1,000 (≈ €11.3k), B-partner would buy 4,000, but if the partner reaches only 800 customers (also invented), ≈ €45k for €12k spent. The order is A > B-paid, yet B-partner > A: the choice does not lie between "B2B" and "consumer", it lies in each option's channel and what it costs per customer.
B matches A per euro spent when CAC is about €49 (71.3 / 1.46); above it A wins on this measure, below it B does. But A's €3,000 and B-partner's €15 are equally unmeasured, and A puts 20 customers on
€60,000 (a concentration risk) while B-partner rests on one partner reaching 800. So the conclusion states: "the order depends on the two CACs, and neither is measured; find out both (a few real outreach
attempts, a partner's actual reach) before ranking". Unknown take rate or cohort curve stay "not evaluated" and the conclusion conditional.

## Scenarios and sensitivity
- **Three scenarios** (conservative, base, optimistic) with visible inputs and formulas; change together the variables that move together (a worse channel also lowers conversion).
- **Sensitivity**: vary the 2-3 variables that move the result most by ±30%; what moves the conclusion is verified first.

Worked sensitivity (invented base case, infinite-horizon shortcut for clarity): price €40 a month, margin 80% (€32), churn 3% a month, CAC €300. LTV = 32 / 0.03 ≈ €1,067; LTV/CAC ≈ 3.6; payback ≈ 9.4 months.
Churn 3.9% → LTV ≈ €821, ratio 2.7; churn 2.1% → ≈ €1,524, ratio 5.1. CAC €390 → ratio 2.7; CAC €210 → ratio 5.1. Price €28 → ratio 2.5, assuming
margin stays 80% and churn does not change, which is optimistic. Against a reference ratio of 3 (used only as a marker),
the ratio crosses it if churn exceeds about 3.6%, or CAC about €356, or the price falls below about €34. Verify first the cheapest of the three: the price by asking for payment, CAC by a small paid test, churn only over months.

## Quality of numbers
- Label every input: **data** (with source), **reported** (unverified source), **assumption**; a model of assumptions only is an exercise in reasoning and says so.
- A benchmark is a starting point: your segment may differ. Consider concentration risk (one customer, channel or platform). No decimals the uncertainty cannot support.

## Mistakes to avoid
Options evaluated with different discipline; revenue shown as margin or cash; ignoring take rates, acquisition costs, taxes, refunds; a universal threshold used as a condition; invented churn or
an unbounded horizon; a missing input read as zero; a single scenario as "the number".

## What a result can look like
Usually (in a discussion, only what changes the decision): assumptions with labels; the same fields for each option; the variable that decides the order; cash peak and time to break-even; the cheapest move to verify the critical variable.
