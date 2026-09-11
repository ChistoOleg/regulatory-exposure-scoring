#!/usr/bin/env python3
"""Build a compact ETS sector pressure index from the raw EEA EU ETS export.

Why this exists
---------------
The EEA publishes the EU ETS data viewer dataset as an 84,000 row spreadsheet
covering 36 countries, 31 activity codes and the years 2005 to 2025. Parsing
that on every pipeline run would be wasteful, so this script reduces it once to
a small CSV the module reads instantly.

What the source data can and cannot tell us
-------------------------------------------
It is aggregated by country, activity code and year. It contains no operator or
installation names, so it CANNOT confirm that a particular company holds an ETS
permit. Anyone expecting company level ETS membership from this file will be
disappointed, and the module must not pretend otherwise.

What it can tell us is how heavy the carbon burden is for a given sector in a
given country, which is a real commercial signal:

    deficit = verified emissions - freely allocated allowances

A positive deficit means installations in that sector and country had to buy
allowances to cover their emissions. That is direct cash exposure to the carbon
price, and it is exactly the pain an energy and emissions platform addresses.
A sector sitting on surplus free allowances feels far less of it.

Sector groupings follow the published Bayer (2019) grouping of EEA activity
codes, as used by Bruegel: energy 20-21, metals 22-28, minerals 29-34,
paper 35-36, chemicals 37-44. Aviation is code 10 and maritime code 50. The
aggregates 20-99 (all stationary) and 21-99 are skipped so nothing is counted
twice.

Usage:
    python3 scripts/build_ets_index.py --input ETS_Database_July_2026.xlsx \
        --out sample_data/ets_sector_index.csv
"""
from __future__ import annotations

import argparse
import csv
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gtm_qualifier.enrichment.tabular import read_table

# Published grouping of EEA main activity codes (Bayer 2019, as used by Bruegel).
SECTOR_GROUPS = {
    "energy": [20, 21],
    "metals": [22, 23, 24, 25, 26, 27, 28],
    "minerals": [29, 30, 31, 32, 33, 34],
    "paper": [35, 36],
    "chemicals": [37, 38, 39, 40, 41, 42, 43, 44],
    "aviation": [10],
    "maritime": [50],
}
CODE_TO_GROUP = {code: group for group, codes in SECTOR_GROUPS.items() for code in codes}

VERIFIED = "2. Verified emissions"
FREE_ALLOC = "1.1 Freely allocated allowances"


def build(input_path: str, latest_year: int | None = None) -> list:
    headers, rows = read_table(input_path)
    required = {"country_code", "main_activity_code", "citl_information", "year", "value"}
    missing = required - set(headers)
    if missing:
        raise SystemExit(f"{input_path} is missing expected columns: {sorted(missing)}")

    # country -> group -> year -> {"verified": x, "free": y}
    acc: dict = {}
    years_seen = set()
    for r in rows:
        code_raw = str(r.get("main_activity_code", "")).strip()
        if "-" in code_raw:          # 20-99 and 21-99 are aggregates, skip
            continue
        try:
            code = int(code_raw)
            year = int(str(r.get("year", "")).strip())
            value = float(str(r.get("value", "") or 0).replace(",", ""))
        except ValueError:
            continue
        group = CODE_TO_GROUP.get(code)
        if group is None:
            continue                  # code 99 "other", and any future codes
        info = str(r.get("citl_information", "")).strip()
        key = ("verified" if info == VERIFIED
               else "free" if info == FREE_ALLOC else None)
        if key is None:
            continue
        country = str(r.get("country_code", "")).strip().upper()
        years_seen.add(year)
        slot = acc.setdefault(country, {}).setdefault(group, {}).setdefault(
            year, {"verified": 0.0, "free": 0.0})
        slot[key] += value

    if latest_year is None:
        # Use the newest year that actually has verified emissions recorded,
        # since the most recent row is often allocation only.
        candidates = [y for y in sorted(years_seen, reverse=True)
                      if any(g.get(y, {}).get("verified", 0) > 0
                             for c in acc.values() for g in [c.get(grp, {})
                                                             for grp in c])]
        latest_year = candidates[0] if candidates else max(years_seen)

    out = []
    for country, groups in sorted(acc.items()):
        for group, by_year in sorted(groups.items()):
            cur = by_year.get(latest_year)
            if not cur or cur["verified"] <= 0:
                continue
            # Drop trivially small pairs: a sector with a few hundred tonnes in a
            # country is a rounding artefact, not a market, and a ratio computed
            # from it is noise.
            if cur["verified"] < 1000:
                continue
            prev = by_year.get(latest_year - 3, {})
            deficit = cur["verified"] - cur["free"]
            out.append({
                "country_code": country,
                "sector_group": group,
                "year": latest_year,
                "verified_emissions_t": round(cur["verified"]),
                "free_allocation_units": round(cur["free"]),
                "deficit_units": round(deficit),
                # share of emissions NOT covered by free allowances, so the part
                # the sector had to buy. Clamped to 0..1 for use as a signal.
                "deficit_ratio": round(max(0.0, min(1.0, deficit / cur["verified"])), 4),
                "verified_3y_change_pct": (
                    round((cur["verified"] - prev["verified"]) / prev["verified"] * 100, 1)
                    if prev.get("verified") else ""),
            })
    return out, latest_year


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Build the ETS sector pressure index")
    p.add_argument("--input", required=True, help="raw EEA EU ETS export (.xlsx or .csv)")
    p.add_argument("--out", default="sample_data/ets_sector_index.csv")
    p.add_argument("--year", type=int, help="pin a reference year instead of the latest")
    args = p.parse_args(argv)

    rows, year = build(args.input, args.year)
    if not rows:
        raise SystemExit("No usable rows found. Is this the EEA EU ETS data viewer export?")

    fields = ["country_code", "sector_group", "year", "verified_emissions_t",
              "free_allocation_units", "deficit_units", "deficit_ratio",
              "verified_3y_change_pct"]
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)

    countries = len({r["country_code"] for r in rows})
    print(f"reference year: {year}")
    print(f"{len(rows)} country/sector pairs across {countries} countries -> {args.out}")
    buyers = [r for r in rows if r["deficit_ratio"] > 0.5]
    print(f"{len(buyers)} pairs bought more than half their allowances on the market")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
