#!/usr/bin/env python3
"""Compare different ICP filtration settings on the same company list.

This is the tuning harness: instead of editing config.py, re-running, and trying
to remember which settings produced which numbers, this runs one input file
through several named settings and prints a comparison table.

Usage:
    python3 run_scenarios.py                                  # sample data, all scenarios
    python3 run_scenarios.py --input my_companies.csv
    python3 run_scenarios.py --input apollo_export.csv --preset apollo
    python3 run_scenarios.py --only baseline,midmarket

Each scenario also writes its full results to scenario_output/<name>.json so you
can open any single run in detail.

To add or change a scenario, edit build_scenarios() below. Every scenario is just
an ICPConfig with different values, so anything in config.py can be varied here.
"""
from __future__ import annotations

import argparse
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from gtm_qualifier import ICPConfig, Qualifier, SuppressionList, Verdict, Tier
from gtm_qualifier.config import INDUSTRIAL_KEYWORDS, PERSONA_KEYWORDS
from gtm_qualifier.datasources import CSVDataSource, ProviderCSVDataSource
from gtm_qualifier.sinks import FileSink
from gtm_qualifier.enrichment import (Enricher, SBTiSignalSource, CBAMSignalSource,
                                      ETSFileSignalSource, ETSSectorInference,
                                      load_aliases)


def build_scenarios() -> dict:
    """The settings to compare. Add your own entries here.

    Every value not passed falls back to the default in config.py, so each
    scenario only states what it changes.
    """
    return {
        # 1. Exactly what ships today: CSRD scale, industrial only.
        "baseline": ICPConfig(),

        # 2. Lower the size bar: catches mid-market industrials that are below
        #    CSRD scope now but will be pulled in by supply-chain reporting.
        "midmarket": ICPConfig(
            min_employees=250,
            min_revenue_eur=50_000_000,
        ),

        # 3. Widen the sectors: adds logistics, utilities, data centres, retail
        #    property, all energy-intensive but not classic manufacturing.
        "wide_sectors": ICPConfig(
            industrial_keywords=INDUSTRIAL_KEYWORDS | {
                "logistic", "transport", "warehous", "utilit", "energy",
                "data cent", "data-cent", "retail", "hospitality", "real estate",
            },
        ),

        # 4. Stricter tiers: same companies qualify, but Tier A is harder to
        #    reach, so the priority list sales actually works is shorter.
        "strict_tiers": ICPConfig(
            tier_a_min=80,
            tier_b_min=60,
            tier_c_min=35,
        ),

        # 5. Regulation-led scoring: weight the compulsory drivers (EU ETS, CBAM,
        #    SBTi) far above the voluntary ones. Weights still total 100.
        "regulation_first": ICPConfig(
            signal_weights={
                "sbti": 18,
                "net_zero": 6,
                "esg_report": 6,
                "eu_ets": 30,
                "cbam": 20,
                "recent_hire": 5,
                "sust_roles": 8,
                "footprint": 7,
            },
        ),

        # 6. Calibrated to obtainable signals: the shipped weights assume eight
        #    signals, but free public sources cover only four (SBTi, net-zero,
        #    ETS inferred, CBAM). This reweights those four to sum to 100 and
        #    sets tier lines at meaningful cuts of the reachable range, so the
        #    ranking discriminates instead of clustering at the boundary.
        #    Obtainable max: 57 -> 100. A=70+ (multiple strong regulatory
        #    signals), B=45+ (SBTi plus one more), C=25+ (one real signal).
        "calibrated": ICPConfig(
            signal_weights={
                "sbti": 30,
                "net_zero": 20,
                "eu_ets": 30,
                "cbam": 20,
                "esg_report": 0,
                "recent_hire": 0,
                "sust_roles": 0,
                "footprint": 0,
            },
            tier_a_min=70,
            tier_b_min=45,
            tier_c_min=25,
        ),

        # 7. Persona-relaxed: treat any senior contact as reachable, not just
        #    sustainability or operations titles. Useful to see how many good-fit
        #    companies we currently lose purely on contact data.
        "persona_relaxed": ICPConfig(
            persona_keywords=PERSONA_KEYWORDS | {
                "ceo", "coo", "director", "head of", "vp", "chief", "manager",
            },
        ),
    }


def load_records(path: str, preset: str | None) -> list:
    if preset:
        return list(ProviderCSVDataSource(path, preset=preset).fetch())
    return list(CSVDataSource(path).fetch())


def check_weights(name: str, cfg: ICPConfig) -> None:
    total = sum(cfg.signal_weights.values())
    if round(total, 2) != 100:
        print(f"  note: scenario '{name}' signal weights total {total}, not 100. "
              f"Scores will not span the full 0 to 100 range.")


def summarise(results) -> dict:
    counts = Counter(r.verdict for r in results)
    tiers = Counter(r.tier for r in results if r.verdict == Verdict.QUALIFIED)
    ranked = sorted(
        [r for r in results if r.verdict in (Verdict.QUALIFIED, Verdict.NURTURE)],
        key=lambda r: r.priority_score, reverse=True,
    )
    return {
        "qualified": counts.get(Verdict.QUALIFIED, 0),
        "a": tiers.get(Tier.A, 0),
        "b": tiers.get(Tier.B, 0),
        "c": tiers.get(Tier.C, 0),
        "nurture": counts.get(Verdict.NURTURE, 0),
        "disqualified": counts.get(Verdict.DISQUALIFIED, 0),
        "drop": counts.get(Verdict.DROP, 0),
        "review": counts.get(Verdict.NEEDS_REVIEW, 0),
        "top": ranked[0] if ranked else None,
        "by_id": {r.company_id: r for r in results},
    }


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Compare ICP filtration settings")
    p.add_argument("--input", default="sample_data/companies.csv",
                   help="company CSV (default sample_data/companies.csv)")
    p.add_argument("--preset", help="provider preset if the file is a raw export: apollo|cognism|sbti")
    p.add_argument("--suppression", help="CSV with a 'domain' column to suppress")
    p.add_argument("--only", help="comma separated scenario names to run")
    p.add_argument("--outdir", default="scenario_output", help="where per-scenario JSON goes")
    p.add_argument("--sbti", help="SBTi companies file (.xlsx or .csv) for net-zero signals")
    p.add_argument("--sbti-fuzzy", action="store_true", help="allow loose name matching")
    p.add_argument("--aliases", help="CSV of name equivalences: our name,dataset name")
    p.add_argument("--cbam", action="store_true", help="derive CBAM exposure from sector")
    p.add_argument("--ets", help="EU ETS / EUTL export for installation signals")
    p.add_argument("--ets-from-sector", action="store_true",
                   help="INFER EU ETS coverage from sector and country (not verified)")
    args = p.parse_args(argv)

    if not os.path.exists(args.input):
        raise SystemExit(f"Input file not found: {args.input}")

    records = load_records(args.input, args.preset)

    sources = []
    if args.sbti:
        sources.append(SBTiSignalSource(
            args.sbti, fuzzy=args.sbti_fuzzy,
            aliases=load_aliases(args.aliases) if args.aliases else None))
    if args.ets:
        sources.append(ETSFileSignalSource(args.ets))
    elif args.ets_from_sector:
        sources.append(ETSSectorInference())
    if args.cbam:
        sources.append(CBAMSignalSource())
    if sources:
        enricher = Enricher(sources)
        for line in enricher.describe():
            print(line)
        records, enrich_report = enricher.enrich(records)
        print(enrich_report.render())

    suppression = (SuppressionList.from_csv(args.suppression)
                   if args.suppression else SuppressionList())

    scenarios = build_scenarios()
    if args.only:
        wanted = [s.strip() for s in args.only.split(",") if s.strip()]
        unknown = [w for w in wanted if w not in scenarios]
        if unknown:
            raise SystemExit(f"Unknown scenario(s): {', '.join(unknown)}. "
                             f"Available: {', '.join(scenarios)}")
        scenarios = {k: scenarios[k] for k in wanted}

    os.makedirs(args.outdir, exist_ok=True)
    print(f"\nInput: {args.input}  ({len(records)} companies)")
    print(f"Scenarios: {', '.join(scenarios)}\n")

    summaries = {}
    for name, cfg in scenarios.items():
        check_weights(name, cfg)
        results = Qualifier(config=cfg, suppression=suppression).qualify(records)
        FileSink(os.path.join(args.outdir, f"{name}.json"), "json").write(results)
        summaries[name] = summarise(results)

    # comparison table
    header = (f"{'SCENARIO':<18}{'QUAL':>5}{'A':>4}{'B':>4}{'C':>4}"
              f"{'NURT':>6}{'DISQ':>6}{'DROP':>6}{'REVIEW':>8}   TOP SCORING")
    print(header)
    print("-" * len(header))
    for name, s in summaries.items():
        top = s["top"]
        top_txt = f"{top.name} ({top.priority_score:.0f})" if top else "-"
        print(f"{name:<18}{s['qualified']:>5}{s['a']:>4}{s['b']:>4}{s['c']:>4}"
              f"{s['nurture']:>6}{s['disqualified']:>6}{s['drop']:>6}{s['review']:>8}   {top_txt}")

    # what changed versus baseline
    if "baseline" in summaries and len(summaries) > 1:
        base = summaries["baseline"]["by_id"]
        print("\nChanges versus baseline:")
        for name, s in summaries.items():
            if name == "baseline":
                continue
            changed = []
            for cid, res in s["by_id"].items():
                before = base.get(cid)
                if before and before.verdict != res.verdict:
                    changed.append(f"{res.name}: {before.verdict.value} -> {res.verdict.value}")
            if changed:
                print(f"\n  {name} ({len(changed)} changed)")
                for line in changed[:12]:
                    print(f"    {line}")
                if len(changed) > 12:
                    print(f"    ... and {len(changed) - 12} more")
            else:
                print(f"\n  {name}: no verdict changes (scores or tiers may still differ)")

    print(f"\nPer-scenario results written to {args.outdir}/\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
