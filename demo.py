#!/usr/bin/env python3
"""Live demo of the GTM agent. Safe to run in front of an audience.

    python3 demo.py            run everything
    python3 demo.py --step 3   run one section
    python3 demo.py --list     show the sections

Requires nothing: no API keys, no network, no accounts. It uses the bundled
sample data and a simulated model response, so it cannot fail because a service
is slow or a key expired. Nothing is sent anywhere.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from gtm_qualifier import (Company, Qualifier, ICPConfig, SuppressionList,
                           Verdict, run_pipeline)
from gtm_qualifier.enrichment import (Enricher, SBTiSignalSource, CBAMSignalSource,
                                      CDPSignalSource)

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLE = os.path.join(HERE, "sample_data", "companies.csv")
DEMO_CO = os.path.join(HERE, "sample_data", "demo_companies.csv")
DEMO_SBTI = os.path.join(HERE, "sample_data", "demo_sbti.csv")
SUPPRESS = os.path.join(HERE, "sample_data", "suppression.csv")
SBTI = os.path.join(HERE, "sample_data", "sbti_SAMPLE_FOR_TESTING.xlsx")

W = 74


def header(n, title, subtitle=""):
    print()
    print("=" * W)
    print(f"  {n}. {title}")
    if subtitle:
        print(f"     {subtitle}")
    print("=" * W)


def pause(args):
    if not args.no_pause:
        try:
            input("\n   [enter to continue] ")
        except EOFError:
            pass


# ---------------------------------------------------------------- 1
def step_1(args):
    header(1, "THE PROBLEM", "A raw list of companies, most of which are not ours")
    import csv
    with open(SAMPLE, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    print(f"\n   {len(rows)} companies straight from a data provider.\n")
    for r in rows[:6]:
        emp = r.get("employees") or "?"
        print(f"     {r['name'][:34]:<35} {str(r.get('country') or '?'):<14} "
              f"{str(r.get('sector') or '?')[:22]:<23} {emp:>7}")
    print(f"     ... and {len(rows) - 6} more")
    print("\n   Doing this by hand is a few minutes each, and two people would")
    print("   not reach the same answers.")
    pause(args)


# ---------------------------------------------------------------- 2
def step_2(args):
    header(2, "QUALIFICATION", "Four filters, then a verdict with the reason attached")
    suppression = SuppressionList.from_csv(SUPPRESS)
    results = Qualifier(config=ICPConfig(), suppression=suppression).qualify(
        _load(SAMPLE))
    counts = {}
    for r in results:
        counts[r.verdict.value] = counts.get(r.verdict.value, 0) + 1
    print()
    for verdict in ("QUALIFIED", "NURTURE", "NEEDS_REVIEW", "DISQUALIFIED", "DROP"):
        if counts.get(verdict):
            print(f"     {verdict:<14} {counts[verdict]}")

    print("\n   Every decision carries its reason. A few examples:\n")
    shown = set()
    for r in results:
        if r.verdict.value in shown:
            continue
        shown.add(r.verdict.value)
        reason = (r.reasons[0] if r.reasons else "")[:44]
        print(f"     {r.name[:28]:<29} {r.verdict.value:<13} {reason}")
    print("\n   Nothing is a black box. If sales disagrees with a rejection,")
    print("   we can see which rule caused it and change that rule.")
    pause(args)


# ---------------------------------------------------------------- 3
def step_3(args):
    header(3, "ENRICHMENT", "Free public data turns a filter into a ranking")
    records = _load(DEMO_CO)

    before = Qualifier(config=ICPConfig()).qualify([dict(r) for r in records])
    fits = [r for r in before if r.verdict in (Verdict.QUALIFIED, Verdict.NURTURE)]
    print(f"\n   A provider export gives firmographics only. {len(fits)} of "
          f"{len(records)} fit the ICP,")
    print("   but the scores are all near zero, so nothing can be prioritised:\n")
    print(f"     {'SCORE':>5}  {'VERDICT':<10} COMPANY")
    for r in sorted(fits, key=lambda r: -r.priority_score)[:5]:
        print(f"     {r.priority_score:>5.0f}  {r.verdict.value:<10} {r.name[:38]}")

    sources = [SBTiSignalSource(DEMO_SBTI),
               CDPSignalSource(os.path.join(HERE, 'sample_data', 'demo_cdp.csv')),
               CBAMSignalSource()]
    enriched, report = Enricher(sources).enrich([dict(r) for r in records])
    print("\n   Now merge the free public climate databases:\n")
    print("   " + report.render().replace("\n", "\n   "))

    after = Qualifier(config=ICPConfig()).qualify(enriched)
    ranked = sorted([r for r in after if r.verdict in (Verdict.QUALIFIED, Verdict.NURTURE)],
                    key=lambda r: -r.priority_score)
    print("\n   Same companies, now ranked:\n")
    print(f"     {'SCORE':>5}  {'TIER':<5} {'VERDICT':<10} COMPANY")
    for r in ranked[:6]:
        print(f"     {r.priority_score:>5.0f}  {r.tier.value:<5} {r.verdict.value:<10} {r.name[:34]}")
    print("\n   Sources: the SBTi net zero database (15,000+ companies, free),")
    print("   EEA EU ETS Union Registry data (free), CBAM scope (derived, free),")
    print("   and CDP disclosure scores (licensed; scoring weight is 0 until the")
    print("   team decides how to use it).")
    pause(args)


def step_8(args):
    header(8, "ONE CALL FOR THE AI HUB", "The whole agent behind a single function")
    print("""
     from gtm_qualifier import run_pipeline

     result = run_pipeline({
         "source": "provider", "input_path": "apollo_export.csv",
         "preset": "apollo", "sbti_path": "companies-excel.xlsx",
         "cbam": True, "hubspot": True,
     })
""")
    out = run_pipeline({"source": "csv", "input_path": SAMPLE,
                        "suppression_path": SUPPRESS, "cbam": True,
                        "audit_path": None, "out_path": None})
    print(f"     ok       : {out['ok']}")
    print(f"     stages   : {[s['stage'] for s in out['stages']]}")
    print(f"     summary  : {out['summary']}")
    print(f"     warnings : {len(out['warnings'])}")
    print("\n   Plain dict in, plain dict out. The HUB needs no knowledge of")
    print("   what is inside. The command line calls this same function, so the")
    print("   two cannot drift apart. Also available over HTTP with a bearer token.")
    print("\n   Note: outreach drafting is available here, but this call can never")
    print("   send. Sending stays a separate, deliberate step.")
    pause(args)


# ---------------------------------------------------------------- helpers
def _load(path):
    import csv
    with open(path, newline="", encoding="utf-8") as f:
        return [dict(r) for r in csv.DictReader(f)]


def step_4(args):
    """What carbon actually costs a sector, from real EEA data."""
    header(4, "MEASURED REGULATORY PRESSURE",
           "What carbon actually costs a sector, from real EEA data")
    from gtm_qualifier.enrichment.ets_sector import ETSSectorPressureSource

    index = os.path.join(HERE, "sample_data", "ets_sector_index.csv")
    if not os.path.exists(index):
        print("   ETS index not built. Run scripts/build_ets_index.py first.")
        return
    src = ETSSectorPressureSource(index)
    cov = src.coverage()
    print(f"\n   EEA EU ETS Union Registry data, reference year {cov['reference_year']}.")
    print(f"   {cov['pairs']} country and sector pairs across {cov['countries']} countries.")
    print("\n   The question this answers is not 'is this company in the ETS'.")
    print("   The public data cannot say that: it has no operator names. It answers")
    print("   'what does carbon actually cost this sector, in this country, now'.\n")

    rows = [("Germany", "Power Generation"), ("Germany", "Steel Manufacturing"),
            ("Belgium", "Chemicals"), ("France", "Cement"),
            ("Netherlands", "Refining")]
    print(f"   {'Country':<14}{'Sector':<20}{'Bought on market':>18}")
    print("   " + "-" * 52)
    for country, sector in rows:
        found = src.lookup(country, sector)
        if not found:
            continue
        print(f"   {country:<14}{sector:<20}{found['deficit_ratio']:>17.0%}")

    print("\n   That spread is the point. Free allocation still shields the carbon")
    print("   leakage sectors, while power generation has been fully auctioned")
    print("   since 2013, so two prospects with similar emissions can face very")
    print("   different urgency. The old version of this signal was a hardcoded")
    print("   guess that treated them the same.")

    found = src.lookup("Germany", "Power Generation")
    if found:
        print("\n   Every number carries its arithmetic:")
        print(f"   {found['derivation'][:150]}")
    pause(args)


STEPS = [
    (1, "The problem", step_1),
    (2, "Qualification", step_2),
    (3, "Enrichment and ranking", step_3),
    (4, "Measured regulatory pressure", step_4),
    (5, "One call for the AI HUB", step_8),
]


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="GTM agent demo")
    p.add_argument("--step", type=int, help="run one section only")
    p.add_argument("--list", action="store_true", help="list the sections")
    p.add_argument("--no-pause", action="store_true", help="do not wait between sections")
    args = p.parse_args(argv)

    if args.list:
        for n, title, _ in STEPS:
            print(f"  {n}. {title}")
        return 0

    print("\n" + "=" * W)
    print("  ICP QUALIFICATION ENGINE")
    print("  Automated lead qualification and outreach drafting")
    print("=" * W)
    print("\n  No API keys, no network, nothing sent. Sample data throughout.")

    chosen = [s for s in STEPS if args.step is None or s[0] == args.step]
    if not chosen:
        raise SystemExit(f"--step must be between 1 and {len(STEPS)}")
    for _, _, fn in chosen:
        fn(args)

    print("\n" + "=" * W)
    print("  END OF DEMO")
    print("=" * W + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
