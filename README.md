# Regulatory exposure scoring engine

[![CI](https://github.com/ChistoOleg/regulatory-exposure-scoring/actions/workflows/ci.yml/badge.svg)](https://github.com/ChistoOleg/regulatory-exposure-scoring/actions/workflows/ci.yml)

Two European companies with similar emissions can face very different carbon
costs. Under the EU Emissions Trading System a company pays only for the
emissions not covered by the allowances it receives for free, and free
allocation differs sharply by sector. Power generators in most member states
have bought all their allowances at auction since 2013, while sectors judged at
risk of carbon leakage, such as steel, still receive most or all of theirs for
free. That shield is now being withdrawn. The Carbon Border Adjustment Mechanism
(CBAM) entered its definitive period in 2026, and free allocation for the goods
it covers (cement, iron and steel, aluminium, fertilisers, electricity and
hydrogen) is phased out between 2026 and 2034.

This project turns that structure into a measurable signal. From the EEA's EU
ETS registry data (84,056 rows) it derives, by sector and country, the share of
verified emissions not covered by free allocation. It combines that with CBAM
coverage and climate commitments and disclosures (SBTi, CDP) to rank companies
by their exposure to carbon regulation. Every score carries the arithmetic that
generated it.

## Results in brief

- **The derived carbon-cost measure matches the allocation rules.** The share of
  verified emissions not covered by free allocation is 0.87 for German power
  and heat, 0.69 for Dutch refining, 0.00 for German metals and 1.00 for
  maritime (July 2026 release, reference year 2025).
- **The sector mapping was checked against the EEA's own translation file.**
  Pre-2013 categories map to the expected activity codes for 85% to 96% of
  installations, depending on the category.
- **Testing on real company data changed the model twice.** With the first
  weights no company could reach the top tier (highest attainable score 47
  against a Tier A threshold of 70). After reweighting, the top observed score
  is 80. The initial sector filter also rejected companies that were already
  customers.
- **Name matching is exact only.** Fuzzy matching attached one company's
  emissions targets to a different company with a similar name.

## Background

This began as a commercial problem during an internship at a B2B climate
software company: the sales team had no consistent method for deciding which
companies were worth approaching, and the decision was being made case by case.
I was asked to find a better approach and built this.

The published version is generalised. Client names, employer-specific targeting
configuration, internal roadmaps and the platform team's integration
requirements have been removed. What remains is the modelling and data work,
which is mine.

## The problem, stated quantitatively

Given a set of companies, produce a ranking that reflects how much pressure each
one faces from carbon regulation, using only data that can be obtained and
audited. Three constraints shaped the design:

1. **Scores must be decomposable.** A number a domain expert cannot interrogate
   gets ignored the first time it disagrees with their intuition.
2. **Absence of evidence is not evidence of absence.** A company with no data
   must be distinguishable from a company that genuinely fails a criterion.
3. **The attainable ceiling must be explicit.** If the available signals cannot
   sum to the maximum score, the model must say so, so that good companies do
   not look mediocre.

## Method

**Screening.** Four hard criteria (geography, sector, size, reachable contact)
partition the input into qualified, borderline, failed and insufficient-data.
Failures record which criterion was missed; insufficient data routes to
enrichment instead of rejection.

**Scoring.** Survivors receive a score in [0, 100] as a weighted sum of signals,
each capped at its weight:

```
score = Σ wᵢ · sᵢ        where Σ wᵢ = 100,  sᵢ ∈ [0, 1]
```

Binary signals take sᵢ ∈ {0, 1}. Continuous signals are scaled and the scaling
is recorded, for example site count as `min(n, 50) / 50`.

**Signals and sources.**

| Signal | Source | Type |
|---|---|---|
| Validated science-based target | SBTi companies database (15,264 entities) | binary |
| Net-zero commitment | SBTi | binary |
| EU ETS sector cost pressure | EEA EU ETS Union Registry, 84,056 rows | continuous |
| CBAM scope exposure | derived from sector classification | binary |
| CDP disclosure band | licensed CDP export | banded |
| Site footprint, team indicators | commercial provider export | continuous |

## Deriving carbon cost from EU ETS data

The EEA publishes EU ETS data covering roughly 15,000 stationary installations,
aggregated by country, activity code and year, 2005 to 2025.

I went to this dataset expecting to identify which specific companies hold
carbon permits. It contains no operator or installation names, so that is
impossible. It can answer a different and more useful question: how much carbon
actually costs a given sector in a given country.

Verified emissions alone do not answer that, because a large share of allowances
are still handed out free to sectors deemed at risk of carbon leakage. What
matters is the shortfall a sector has to buy on the market:

```
deficit ratio = (verified emissions − freely allocated allowances) / verified emissions
```

Results from the July 2026 release, reference year 2025:

| Country | Sector | Deficit ratio |
|---|---|---|
| Germany | power and heat | 0.87 |
| Netherlands | refining | 0.69 |
| Germany | metals | 0.00 |
| Belgium | chemicals | 0.03 |
| any | maritime | 1.00 |

These figures reproduce known policy, which is the check that the derivation is
sound: the power sector has been fully auctioned since 2013, maritime transport
entered the scheme with no free allocation, and carbon-leakage sectors such as
steel remain substantially shielded. Two firms with comparable emissions can
therefore face entirely different marginal carbon costs, and the ranking
separates them.

Sector groupings follow the published Bayer (2019) grouping of EEA activity
codes used by Bruegel. I checked the code-to-activity mapping against the
EEA's own activity code translation file instead of assuming it: the pre-2013
CITL category for mineral oil refineries maps to code 21 in 89% of
installations, pig iron and steel to code 24 in 85%, glass to 31 in 92%,
ceramics to 32 in 96%.

## Every score carries its derivation

An example score:

```json
{
  "total": 80.4,
  "formula": "sum of points awarded per signal, each capped at its weight; weights total 100",
  "max_possible": 100.0,
  "max_reachable_today": 54.0,
  "contributions": [
    {"signal": "sbti", "weight": 20.0, "points_awarded": 20.0, "present": true,
     "detail": "SBTi database, exact name match"},
    {"signal": "ets_pressure", "weight": 12.0, "points_awarded": 10.4, "present": true,
     "detail": "deficit ratio = (188,408,982 - 24,304,921) / 188,408,982 = 0.87"},
    {"signal": "cdp", "weight": 0.0, "points_awarded": 0.0, "present": false,
     "detail": "no licensed data supplied"}
  ],
  "assumptions": [
    "Signals come from public or licensed sources, not inference, unless a contribution says otherwise",
    "An absent signal scores zero; absence is a lack of evidence for, not evidence against",
    "Tier thresholds are configuration, not derived: A at 70, B at 45, C at 25"
  ]
}
```

`max_reachable_today` is the highest score the obtainable data allows: 54 of
100, because several signals have no obtainable source. Without it, a strong
company scoring 54 looks mediocre when it has in fact scored everything
available. A test asserts that the per-signal contributions sum to the reported
total.

## Calibration

The model was tested against a real 25-company dataset instead of synthetic
fixtures, which led to two corrections.

**The top tier was unreachable.** With the initial weights, the highest
attainable score from obtainable signals was 47, while the Tier A threshold sat
at 70, so no company could reach the top band. Weights were redistributed
toward signals with real sources, moving the top observed score from 47 to 80.
This is why `max_reachable_today` is now computed and returned.

**Screening criteria were narrower than the business they encoded.** The initial
sector filter rejected companies that were already customers, which showed the
criteria had been written from an assumption about the market instead of from
its actual shape.

I found both by running the model against real data early, and both meant
changing decisions I had already made.

`run_scenarios.py` runs one input set through several configurations side by side
and reports which companies change classification under each, so threshold
choices can be made on evidence.

## Limitations

**Sector and country, not company.** The ETS measure describes a sector in a
country. Every record carries a `scope` field saying so, and the model does not
claim that a particular firm holds an ETS permit.

## Data engineering notes

**Streaming the spreadsheet parser.** The EEA export is 84,056 rows. Parsing it
by building the full XML tree held around 500 MB at peak, which is unacceptable
for a module intended to run inside a shared service. Rewriting the parser with
`iterparse` and explicit element release cut peak memory to 96 MB and ran
faster. The reader uses only the standard library's `zipfile` and `xml.etree`.

**Name matching.** Public climate datasets key on company name, not domain.
Matching provider exports to the SBTi register requires normalisation
(case, accents, legal forms, punctuation) and is done with exact matching only.
Fuzzy matching was tested and rejected: it attached one company's emissions
targets to a different company with a similar name, and a wrong signal is worse
than a missing one. Unmatched entities are reported, and `suggest_aliases.py`
proposes rarity-weighted candidate matches for manual review.

**One canonical domain key.** Four hand-written copies of domain normalisation
had drifted apart during development, and one of them failed to strip URL
schemes, silently breaking every match against records whose website field
arrived as a full URL. There is now a single `normalise_domain()` and a
regression test.

## Design choices

**No runtime dependencies.** The whole model is standard library. This was a
deployment constraint originally, and it turned out to be a useful discipline:
no dependency drift, no version pinning, and the parser and table reader had to
be understood instead of imported.

**Configuration over code.** Every threshold, weight and sector rule sits in
`config.py`. Scoring decisions are business decisions, and the person who owns
them should be able to edit them without touching logic.

**Expected failures return a result.** A bad input produces a result object with
`ok: false` and a reason instead of raising an exception, so callers do not have
to wrap every call.

## Testing

```bash
python3 run_tests.py            # all suites
python3 tests/test_ets.py       # one suite
```

92 tests across 8 suites. Three of them are worth describing:

- the score-derivation test asserts that contributions sum to the reported total,
  which caught a scaled signal that was awarding 12 points without recording them
- the ETS suite also tests the data: it checks that each index row is internally
  consistent and that the power sector still carries more allowance pressure
  than steel, so a future data release that breaks an assumption fails the
  tests instead of passing silently
- a weights test asserts the signal weights sum to exactly 100, which caught a
  case where adding a signal let scores exceed their own ceiling

## Running it

The code is standard-library Python and needs Python 3.10 or newer. There is
nothing to install.

```bash
git clone https://github.com/ChistoOleg/regulatory-exposure-scoring.git
cd regulatory-exposure-scoring
python3 demo.py          # full walkthrough, no API keys, no network calls
python3 run_tests.py     # 92 tests across 8 suites
```

To rebuild the ETS index from a new EEA release:

```bash
python3 scripts/build_ets_index.py \
    --input <EEA EU ETS export>.xlsx \
    --out sample_data/ets_sector_index.csv
```

The raw export is not committed, only the 8 KB index derived from it. See
`sample_data/ETS_DATA_SOURCE.md` for the source and the rebuild procedure.

## Repository layout

```
gtm_qualifier/
  api.py              public surface: typed arguments in, JSON-serialisable out
  pipeline.py         load, enrich, score, deliver in a single call
  rules.py            screening criteria and scoring, side-effect free
  qualifier.py        sequences rules into a classification
  config.py           thresholds and weights, in one editable place
  models.py           data types and canonical domain handling
  storage.py          audit log through an injected connection, or a local file
  enrichment/         SBTi, CDP, CBAM, ETS sector pressure, name matching, table reader
  datasources/        CSV, provider exports, API adapter
  sinks/              file output, CRM upsert
scripts/
  build_ets_index.py  reduces the raw EEA export to a compact index
migrations/           schema for the audit table
sample_data/          example inputs and the generated ETS index
tests/                8 suites, 92 tests
```

## Licence

MIT. See `LICENSE`.
