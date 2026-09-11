"""Command line entry point.

A thin wrapper over the same pipeline the AI HUB calls, so there is one code
path rather than two that drift apart. Anything available here is available to
the HUB and vice versa.

  python -m gtm_qualifier.cli --input sample_data/companies.csv --out results.json

  python -m gtm_qualifier.cli --source provider --preset apollo \
      --input apollo_export.csv --sbti companies-excel.xlsx --cbam \
      --out results.json

  APOLLO_API_KEY=... python -m gtm_qualifier.cli --source apollo --apollo-pages 2

This module qualifies and scores. It cannot contact anyone: outreach lives
elsewhere.
"""
from __future__ import annotations

import argparse
import json
import re
import sys

from .config import ICPConfig
from .pipeline import PipelineConfig, GTMPipeline

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


def _safe_term(s: str) -> str:
    """Strip control characters so untrusted names cannot inject terminal escapes."""
    return _CONTROL_CHARS.sub("", s or "")


def _parse_mapping(s: str) -> dict:
    out = {}
    for pair in (s or "").split(","):
        pair = pair.strip()
        if "=" in pair:
            k, v = pair.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def build_config(args) -> PipelineConfig:
    return PipelineConfig(
        source=args.source,
        input_path=args.input,
        preset=args.preset,
        mapping=_parse_mapping(args.mapping) if args.mapping else None,
        apollo_locations=args.apollo_location or None,
        apollo_keywords=args.apollo_keyword or None,
        apollo_min_employees=args.apollo_min_employees,
        apollo_pages=args.apollo_pages,
        sbti_path=args.sbti,
        sbti_name_column=args.sbti_name_column,
        sbti_fuzzy=args.sbti_fuzzy,
        aliases_path=args.aliases,
        cbam=args.cbam,
        cdp_path=args.cdp,
        cdp_score_column=args.cdp_score_column,
        cdp_mode=args.cdp_mode,
        ets_path=args.ets,
        ets_index_path=args.ets_index,
        icp=ICPConfig(),
        suppression_path=args.suppression,
        audit_path=args.audit,
        out_path=args.out,
        out_format=args.fmt,
        hubspot=args.hubspot,
        hubspot_ensure_properties=args.hubspot_setup,
    )


def render(result) -> None:
    if result.enrichment:
        for line in result.enrichment.get("sources", []):
            print(line)
        matched = result.enrichment.get("matched", {})
        if matched:
            total = result.summary.get("total", 0)
            print("Enrichment:")
            for source, n in matched.items():
                tag = "  (inferred)" if source in result.enrichment.get("inferred_sources", []) else ""
                print(f"  {source:<18} matched {n}/{total}{tag}")

    summary = result.summary or {}
    print(f"\nProcessed {summary.get('total', 0)} companies\n")
    for verdict, n in (summary.get("verdicts") or {}).items():
        print(f"  {verdict:<14} {n}")

    ranked = sorted(
        [r for r in result.results if r["verdict"] in ("QUALIFIED", "NURTURE")],
        key=lambda r: r["priority_score"], reverse=True)
    if ranked:
        print("\nRanked pipeline:")
        print(f"  {'SCORE':>5}  {'TIER':<4} {'SEGMENT':<26} COMPANY")
        for r in ranked:
            print(f"  {r['priority_score']:>5.0f}  {r['tier']:<4} "
                  f"{(r['recommended_segment'] or '-'):<26} {_safe_term(r['name'])}")

    if result.delivery and result.delivery.get("file"):
        print(f"\nFull results written to {result.delivery['file']['path']}")
    if result.delivery and result.delivery.get("hubspot"):
        print(f"HubSpot: {result.delivery['hubspot']}")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="ICP qualification and scoring engine")
    p.add_argument("--source", default="csv", choices=["csv", "provider", "apollo"])
    p.add_argument("--input")
    p.add_argument("--preset", help="provider preset: apollo|cognism|sbti")
    p.add_argument("--mapping", help='custom columns, e.g. "Account=name,Web=domain"')
    p.add_argument("--suppression")
    p.add_argument("--out", default="results.json")
    p.add_argument("--format", default="json", choices=["json", "csv"], dest="fmt")
    p.add_argument("--audit", default="audit.log.jsonl")
    p.add_argument("--json", action="store_true", help="print the raw result dict")
    # apollo
    p.add_argument("--apollo-location", action="append")
    p.add_argument("--apollo-keyword", action="append")
    p.add_argument("--apollo-min-employees", type=int, default=1000)
    p.add_argument("--apollo-pages", type=int, default=1)
    # enrichment
    p.add_argument("--sbti", help="SBTi companies file (.xlsx or .csv)")
    p.add_argument("--sbti-name-column")
    p.add_argument("--sbti-fuzzy", action="store_true")
    p.add_argument("--aliases", help="CSV of name equivalences")
    p.add_argument("--cbam", action="store_true")
    p.add_argument("--cdp", help="CDP scores file (.xlsx or .csv)")
    p.add_argument("--cdp-score-column")
    p.add_argument("--cdp-mode", default="disclosure", choices=["disclosure", "gap"])
    # delivery
    p.add_argument("--hubspot", action="store_true",
                   help="write results to HubSpot (needs HUBSPOT_TOKEN)")
    p.add_argument("--hubspot-setup", action="store_true",
                   help="create the seven gtm_ properties before writing")
    p.add_argument("--ets-index", dest="ets_index",
                   help="EEA ETS sector pressure index, from scripts/build_ets_index.py")
    p.add_argument("--ets", help="EU ETS registry file, per company if you have one")
    args = p.parse_args(argv)

    result = GTMPipeline(build_config(args)).run()
    if args.json:
        print(json.dumps(result.to_dict(), indent=2, ensure_ascii=False))
    else:
        render(result)
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
