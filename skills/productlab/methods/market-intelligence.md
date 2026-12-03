# Market and competition

Craft notes, not a checklist. Choose what helps the question. Every relevant figure states its provenance (fact with a source,
unverified source, estimate with assumptions), even if only in plain language. For economic models see `finance.md`.

## Market size: TAM, SAM, SOM
- **TAM**: all possible revenue if every suitable customer bought. **SAM**: the part reachable by your product, in
  the languages, countries, segments and channels served. **SOM**: how much you can reasonably capture in 1-3 years.
- **Prefer bottom-up**: `potential customers × realistic penetration × average revenue per customer`. Top-down ("the market
  is worth X billion, 1% is enough") serves only as an order-of-magnitude check, never as the sole estimate.
- Generic example: 40,000 firms in the country × €600 a year = €24M TAM; the 3,000 reachable through your channel and in your language
  give a SAM of €1.8M; if within three years 30% of those reachable adopt a solution of this kind and you take 15% of them, the SOM is
  €1.8M × 30% × 15% ≈ €81k. Keep the two factors separate (adoption of the category, your share): confusing them is the "1% is enough" mistake.
  The distance between TAM and SOM is the information.
- State the unit and the year, distinguish customers from users, and show the range (conservative / base / high) on the two most uncertain factors.
- **Willingness to pay**: the size of the need is not the size of the market. Look for prices already paid for substitutes, existing budgets,
  the cost of the problem for the customer (hours lost × hourly cost, penalties, missed revenue).

## Demand: what people actually do
Rank the signals by how directly they show demand: **money already paid** (prices and revenue of substitutes, public contracts, app-store grossing),
then **behavior** (searches, downloads, review velocity, community posts), then **stated intent** (surveys, interviews, waiting lists). Stated intent is the
weakest; use it to find vocabulary and objections, not to size the market.
- **Reviews as a proxy for users.** A product with 2,400 reviews after three years: if 1-3% of users leave a review, cumulative users are about
  2,400 / 0.03 = 80,000 up to 2,400 / 0.01 = 240,000. Say it is cumulative, not active, and that the review rate varies by category and country.
- **Search as a funnel.** 9,000 monthly searches across the main term and its synonyms; a site reaching the first results might take 15% of the
  clicks, about 1,350 visits; at 3% visit-to-trial that is about 40 trials a month, and at 25% trial-to-paid about 10 customers a month. Each factor is an
  assumption to test; the point is the order of magnitude and which factor matters most.
- Cross-check two signals that do not share a source. If the search funnel says dozens of customers a month and the competitors' review velocity says
  thousands of users a year, reconcile the gap before trusting either.

## Segmentation and buyer personas
- Segment by **need and behavior** (urgency, frequency, alternatives used, budget, who decides), not by invented
  demographics. A segment is useful if it can be reached through a channel and has a different reason to buy.
- The persona is a synthesis of who chooses and who uses, with: job to be done, current frustration, what would convince them, objections, where
  they look for information. Distinguish user, decision maker, payer, blocker (consumers too: see `channels.md`).
- Choose where to start by comparing a few segments on need, reach and ability to pay; narrow or broad depends on resources and market (see `strategy.md`).
- Do not invent persona details (age, hobbies) that change no decision.

Worked example (invented figures). Three segments for a scheduling tool, scored 1-5 (5 = best) on pain, reachability and willingness to pay, weights 40/30/30:
solo practitioners 4/5/2 → 3.7; small practices of 3-10 people 5/4/4 → 4.4; large chains 5/1/5 → 3.8. Test the ranking by changing the weights: with reachability at 50%
(20/50/30) the scores become 3.9, 4.2 and 3.0. The small practices stay first under both weightings; the order of the other two is fragile, so do not
build a story on it. The numbers are judgments and say so.

## Keywords and intent (a clue, not the centre)
Search volume shows interest and customers' vocabulary, not paid demand; intent (informational, commercial, transactional) says what a searcher wants and whether a page fits. Read trends over several years and synonyms, in the customers' language.

## Evidence status
Say what kind of thing each relevant statement is:
- **Observed fact**: seen on a page you read, with URL, access date and who asserts it ("the vendor's pricing page, accessed 3 Dec, lists €29").
- **Inference**: what you conclude from facts, with the step shown. **Hypothesis**: not yet supported; say what would test it.
- **Not observed is not absent.** A search that finds nothing proves only that you did not find it. Write "not observed on [pages checked] on [date]": "no willingness-to-pay data
  observed on the three review sites and two forums checked on 3 Dec" is a limit; "consumers do not pay" is a claim that needs proof of absence (a market where prices were looked for and none exist).
  Do not discard an option because evidence is missing; it stays open, marked unverified.
- **Snippet or summary = clue; page read = evidence.** Never write "read in full" if you read an excerpt; say what part you saw.
- **Source not accessible** (paywall, block, error): look for lawful alternatives (the official text on another domain, the issuing institution's own document, a dated legal or sector analysis (treated as reported, not primary)), state the limit,
  keep conditional only the conclusions that source touches, and continue the other directions.
- Link each material claim to its source, so a reader can trace it.

## Competitor analysis
- **Map**: direct (same customer and same solution), indirect (same problem, different solution), substitutes (another
  way of solving it, including doing it in-house or not doing it at all).
- **A useful table** for each: who they target, what they promise, price and price structure, acquisition channel, declared
  strengths, weaknesses reported by users, size signals (employees, funding, financial statements, reviews).
- **Look at**: pricing page and its changes, changelog (where they invest), job postings, reviews and support replies, posts and ads. Note the date of each observation and whether it is official or reported.
- **Reviews and unmet needs**: read the 1- to 3-star reviews and classify them into themes with counts; recurring
  themes are opportunities, isolated themes are noise. Distinguish a product defect from a segment defect (if the wrong
  customers buy it). Do not infer sales, share or revenue from downloads and reviews.
- Look for **unserved spaces**: ignored segments, languages, empty price bands, features everyone postpones, channels that
  nobody uses. "Nobody does it" is not enough: explain why they don't (is it not worthwhile?) and why you would.

Worked example (invented figures). 300 one- to three-star reviews of a leading competitor, classified: synchronization failures 102 (34%), a price
increase 63 (21%), missing export 36 (12%), slow support 27 (9%), other 72 (24%). Reading: synchronization failures recurring across several versions
and countries are a product weakness a rival can exploit; the price increase is a switching window that closes when the anger fades; missing export is a cheap
feature gap; slow support is an operations choice. Before building on it: check the dates (are the failures from the current version?), look for the same
theme in another store or forum, and check who writes the reviews (the competitor's real customers or the wrong segment?).

## Usable sources (always with URL, date and provenance)
- Official statistics (national institutes, Eurostat, OECD, World Bank), company registers, public financial statements, regulations.
- Official competitor pages (prices, documentation), app stores, public reviews, industry forums.
- Trend and keyword tools (free versions where they exist).
- Public procurement and demand: the engine's connectors (`PL sources --tag ...`) cover official databases; use them when the
  question requires a structured search, not for a question that a single source answers.
- Paid analyst studies and third-party data: **only with an authorized spending cap**; if there is none, say that they exist and
  that you did not use them. A press release or a promotional article is an unverified source.
An informational web search in conversation and a structured search by the engine are different things: the former is authorized per
topic and does not bypass the gates of the latter (see the rule in `SKILL.md`).

## Mistakes to avoid
A TAM from one analyst figure; interest taken for payment; reviews taken for market share; sources without a date; absence of evidence read as absence; a competitor's price copied without asking who its customer is.

## What a result can look like
In a complete analysis, usually (in a discussion, only what changes the decision): an estimated size with assumptions and range; 2-4 segments with need, urgency and hypothesized willingness to pay; 3-5 competitors with
the differences that matter; themes of unmet need with evidence; the unserved spaces and why. Plus: what you could not
verify and which data would close it.
