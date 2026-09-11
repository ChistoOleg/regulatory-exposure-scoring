"""EU ETS sector pressure, from the real EEA Union Registry dataset.

What this signal is, and what it is not
--------------------------------------
NOT company level. The EEA publishes EU ETS data aggregated by country, activity
code and year. It contains no operator or installation names, so nothing here
proves that a given company holds an ETS permit. Any claim of the form "this
company is an ETS operator" must come from a per company source, and the module
labels that separately as ``eu_ets_installation``.

What it IS: a measured answer to "how much does carbon actually cost this
sector, in this country, right now". The metric is the allowance deficit:

    deficit ratio = (verified emissions - free allocation) / verified emissions

A ratio near 1 means installations in that sector and country bought nearly
every allowance they surrendered, which is direct cash exposure to the carbon
price. A ratio near 0 means free allocation still covers them, so the same
carbon price barely touches their P&L.

That distinction is commercially real. In the July 2026 dataset, German power
sector installations carry a deficit ratio around 0.87 while German steel sits
near 0, because carbon leakage sectors still receive substantial free allowances
and the power sector has been fully auctioned since 2013. Two companies in the
same country with the same emissions can therefore have very different urgency,
and this signal separates them.

It replaces the previous ``ets_from_sector`` guess, which asserted ETS coverage
from a hardcoded sector list with no evidence behind it.

Refresh: the EEA updates the dataset roughly annually. Re-run
``scripts/build_ets_index.py`` against the new export to regenerate the index.
"""
from __future__ import annotations

import csv
import os

# What each EEA activity code covers. These labels are not guesswork: they were
# derived from the EEA's own "Translation of activity codes" file, which maps the
# pre-2013 CITL Annex I categories onto the current codes. Reading the dominant
# translation per old category gives, for example, old category 2 (mineral oil
# refineries) landing on code 21 in 89% of cases, old 5 (pig iron or steel) on
# code 24 in 85%, old 7 (glass) on 31 in 92%, old 8 (ceramics) on 32 in 96%, and
# old 9 (pulp, paper and board) on 36 in 91%. The groupings below then follow the
# published Bayer (2019) grouping used by Bruegel.
ACTIVITY_LABELS = {
    10: "aviation", 20: "combustion of fuels", 21: "refining of mineral oil",
    22: "production of coke", 23: "metal ore roasting or sintering",
    24: "production of pig iron or steel", 25: "processing of ferrous metals",
    26: "production of primary aluminium", 27: "production of secondary aluminium",
    28: "processing of non-ferrous metals", 29: "production of cement clinker",
    30: "production of lime", 31: "manufacture of glass",
    32: "manufacture of ceramics", 33: "manufacture of mineral wool",
    34: "production of gypsum or plasterboard", 35: "production of pulp",
    36: "production of paper or board", 50: "maritime transport",
}

# Which ETS sector group a company's sector belongs to. Keywords are checked in
# order, so put the specific ones first. A sector with no entry gets no signal,
# which is the honest outcome: most retail, telecoms and financial companies do
# not operate ETS installations at all.
_SECTOR_KEYWORDS = [
    (("steel", "iron", "metallurg", "foundry", "aluminium", "aluminum",
      "non-ferrous", "smelt"), "metals"),
    (("cement", "lime", "clinker", "glass", "ceramic", "gypsum", "plaster",
      "mineral wool", "building material", "concrete"), "minerals"),
    (("chemical", "petrochemical", "fertiliser", "fertilizer", "ammonia",
      "industrial gas"), "chemicals"),
    (("pulp", "paper", "cardboard", "packaging board", "carton"), "paper"),
    (("refin", "oil and gas", "petroleum", "power generation", "utilities",
      "electricity", "energy production", "heat generation"), "energy"),
    (("airline", "air transport", "aviation operator"), "aviation"),
    (("shipping", "maritime", "marine transport", "container line"), "maritime"),
]


# Company records carry country names ("Germany"), the EEA data carries ISO codes
# ("DE"). Mapping both ways so either form works.
_COUNTRY_CODES = {
    "austria": "AT", "belgium": "BE", "bulgaria": "BG", "croatia": "HR",
    "cyprus": "CY", "czech republic": "CZ", "czechia": "CZ", "denmark": "DK",
    "estonia": "EE", "finland": "FI", "france": "FR", "germany": "DE",
    "greece": "GR", "hungary": "HU", "iceland": "IS", "ireland": "IE",
    "italy": "IT", "latvia": "LV", "liechtenstein": "LI", "lithuania": "LT",
    "luxembourg": "LU", "malta": "MT", "netherlands": "NL",
    "the netherlands": "NL", "norway": "NO", "poland": "PL", "portugal": "PT",
    "romania": "RO", "slovakia": "SK", "slovenia": "SI", "spain": "ES",
    "sweden": "SE",
}


def country_code_for(country: str | None) -> str:
    """Accept either 'Germany' or 'DE' and return the ISO code."""
    v = (country or "").strip()
    if not v:
        return ""
    if len(v) == 2:
        return v.upper()
    return _COUNTRY_CODES.get(v.lower(), "")


def group_for_sector(sector: str | None) -> str | None:
    """Map a company sector string to an ETS sector group, or None."""
    if not sector:
        return None
    s = sector.lower()
    for keywords, group in _SECTOR_KEYWORDS:
        if any(k in s for k in keywords):
            return group
    return None


# Human readable list of what each group contains, for the derivation string.
_GROUP_CODES = {
    "energy": [20, 21], "metals": [22, 23, 24, 25, 26, 27, 28],
    "minerals": [29, 30, 31, 32, 33, 34], "paper": [35, 36],
    "chemicals": [37, 38, 39, 40, 41, 42, 43, 44],
    "aviation": [10], "maritime": [50],
}
_ACTIVITIES_BY_GROUP = {
    group: (", ".join(ACTIVITY_LABELS[c] for c in codes if c in ACTIVITY_LABELS)
            or f"{group} production activities")
    for group, codes in _GROUP_CODES.items()
}


class ETSSectorPressureSource:
    """Looks up measured carbon cost pressure for a company's country and sector."""

    name = "ets_sector_pressure"

    def __init__(self, index_path: str):
        if not os.path.exists(index_path):
            raise FileNotFoundError(
                f"{index_path} not found. Build it with:\n"
                f"  python3 scripts/build_ets_index.py --input <EEA export> "
                f"--out {index_path}")
        self.index_path = index_path
        self._index: dict = {}
        self.reference_year = None
        self._load()

    def _load(self) -> None:
        with open(self.index_path, newline="", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                country = (row.get("country_code") or "").strip().upper()
                group = (row.get("sector_group") or "").strip().lower()
                if not country or not group:
                    continue
                try:
                    entry = {
                        "verified_emissions_t": float(row["verified_emissions_t"]),
                        "free_allocation_units": float(row["free_allocation_units"]),
                        "deficit_units": float(row["deficit_units"]),
                        "deficit_ratio": float(row["deficit_ratio"]),
                        "year": int(row["year"]),
                    }
                except (KeyError, ValueError):
                    continue
                change = (row.get("verified_3y_change_pct") or "").strip()
                entry["verified_3y_change_pct"] = float(change) if change else None
                self._index[(country, group)] = entry
                self.reference_year = entry["year"]

    # ---------------- lookup ----------------
    def lookup(self, country_code: str | None, sector: str | None) -> dict | None:
        """Return the pressure record for this country and sector, or None.

        The return always carries its own derivation, so a caller can show how
        the number was reached without going back to the source file.
        """
        group = group_for_sector(sector)
        if not group:
            return None
        code = country_code_for(country_code)
        entry = self._index.get((code, group))
        if entry is None:
            return None
        ratio = entry["deficit_ratio"]
        return {
            "sector_group": group,
            "country_code": code,
            "deficit_ratio": ratio,
            "verified_emissions_t": entry["verified_emissions_t"],
            "free_allocation_units": entry["free_allocation_units"],
            "deficit_units": entry["deficit_units"],
            "reference_year": entry["year"],
            "verified_3y_change_pct": entry["verified_3y_change_pct"],
            "scope": "sector and country, not this specific company",
            "activities": _ACTIVITIES_BY_GROUP.get(group, ""),
            "derivation": (
                f"deficit ratio = (verified emissions - free allocation) / verified "
                f"emissions = ({entry['verified_emissions_t']:,.0f} - "
                f"{entry['free_allocation_units']:,.0f}) / "
                f"{entry['verified_emissions_t']:,.0f} = {ratio:.2f}, for "
                f"{group} installations in {code}, {entry['year']}, EEA EU ETS "
                f"Union Registry data"),
        }

    def describe(self) -> str:
        countries = len({c for c, _ in self._index})
        return (f"EEA EU ETS sector pressure: {len(self._index)} country and sector "
                f"pairs across {countries} countries, reference year "
                f"{self.reference_year}")

    def coverage(self) -> dict:
        return {"pairs": len(self._index),
                "countries": len({c for c, _ in self._index}),
                "reference_year": self.reference_year}
