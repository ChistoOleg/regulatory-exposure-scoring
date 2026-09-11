#!/usr/bin/env python3
"""Suggest alias lines for companies that did not match a public dataset.

Name matching is exact by design (see enrichment/names.py for why loose matching
is dangerous), so misses have to be resolved by hand. This finds the candidates
for you: for every company with no exact match, it searches the dataset for
plausible alternatives and prints ready-to-paste alias lines.

    python3 suggest_aliases.py \\
        --input ~/Downloads/apollo-accounts-export.csv --preset apollo \\
        --dataset ~/Downloads/companies-excel.xlsx

Review every suggestion before using it. The tool ranks by shared words, which
is a hint, not proof: "Siemens" and "Siemens Energy" share a word and are
different companies. You are the check that keeps bad matches out.

Save the lines you accept to a CSV and pass it as --aliases on the next run.
"""
from __future__ import annotations

import argparse
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from gtm_qualifier.datasources import CSVDataSource, ProviderCSVDataSource
from gtm_qualifier.enrichment import read_table, normalise
from gtm_qualifier.enrichment.names import tokens
from gtm_qualifier.enrichment.sbti import _find_column

_NAME_CANDIDATES = ("company name", "company_name", "company", "organisation name",
                    "organization name", "organisation", "organization", "name")

# Words too common to be evidence of a match on their own.
_STOPWORDS = {"group", "holding", "holdings", "company", "international", "europe",
              "european", "industries", "industrial", "systems", "solutions",
              "technologies", "services", "and", "de", "van", "der"}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Suggest alias lines for unmatched companies")
    p.add_argument("--input", required=True, help="your company CSV")
    p.add_argument("--preset", help="provider preset if the input is a raw export")
    p.add_argument("--dataset", required=True, help="public dataset (.xlsx or .csv)")
    p.add_argument("--dataset-name-column", help="override the dataset's name column")
    p.add_argument("--max", type=int, default=3, help="candidates to show per company")
    args = p.parse_args(argv)

    records = list(ProviderCSVDataSource(args.input, preset=args.preset).fetch()
                   if args.preset else CSVDataSource(args.input).fetch())

    headers, rows = read_table(args.dataset)
    name_col = args.dataset_name_column or _find_column(headers, _NAME_CANDIDATES)
    if not name_col:
        raise SystemExit(f"No name column found. Headers: {headers[:12]}")

    exact = {}
    token_index = {}
    doc_freq = {}
    for row in rows:
        raw = str(row.get(name_col, "")).strip()
        key = normalise(raw)
        if not key:
            continue
        exact.setdefault(key, raw)
        for tok in tokens(raw):
            if tok not in _STOPWORDS and len(tok) >= 2:
                token_index.setdefault(tok, set()).add(key)
                doc_freq[tok] = doc_freq.get(tok, 0) + 1

    print(f"\nDataset: {len(exact)} companies from {args.dataset} (column '{name_col}')")
    print(f"Input:   {len(records)} companies from {args.input}\n")

    matched, unmatched = 0, []
    for rec in records:
        name = rec.get("name") or ""
        if normalise(name) in exact:
            matched += 1
        elif name:
            unmatched.append(name)

    print(f"Exact matches: {matched}/{len(records)}")
    if not unmatched:
        print("Nothing left to alias.\n")
        return 0

    print(f"Unmatched: {len(unmatched)}\n")
    print("Suggested aliases (REVIEW EACH ONE before using):")
    print("-" * 64)

    suggestions = 0
    for name in unmatched:
        query = tokens(name)
        signif = {t for t in query if t not in _STOPWORDS and len(t) >= 2}
        # Weight each shared word by how rare it is in the dataset. A word like
        # "hotels" appears in hundreds of names and proves nothing; "zf" appears
        # in a handful and is real evidence. Without this, two generic shared
        # words outrank one distinctive word, which is how "IHG Hotels" gets
        # matched to "Host Hotels" ahead of a correct answer.
        candidates = {}
        evidence = {}
        for tok in signif:
            freq = doc_freq.get(tok, 0)
            if freq == 0:
                continue
            weight = 1.0 / math.log(2 + freq)
            for key in token_index.get(tok, ()):
                candidates[key] = candidates.get(key, 0) + weight
                if weight > evidence.get(key, (0, ""))[0]:
                    evidence[key] = (weight, tok)
        if not candidates:
            print(f"\n  {name}")
            print("      no candidates found (likely absent from the dataset,")
            print("      or listed under a parent company)")
            continue
        ranked = sorted(candidates.items(),
                        key=lambda kv: (-kv[1], len(kv[0])))[:args.max]
        print(f"\n  {name}")
        for key, score in ranked:
            tok = evidence.get(key, (0, "?"))[1]
            freq = doc_freq.get(tok, 0)
            strength = "strong" if freq <= 3 else ("weak" if freq > 25 else "medium")
            print(f"      {name},{exact[key]}")
            print(f"          on '{tok}' ({freq} companies share it) -> {strength}")
            suggestions += 1

    print("\n" + "-" * 64)
    print(f"{suggestions} suggestion(s). Paste the correct lines into a CSV, for example:")
    print("\n  our name,dataset name")
    print("  ZF Group,ZF Friedrichshafen AG\n")
    print("then re-run with:  --aliases my_aliases.csv\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
