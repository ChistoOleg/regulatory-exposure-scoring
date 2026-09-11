"""Flexible provider-CSV importer - bulk-load a list without retyping it.

Export a company list from any tool (Apollo, Cognism, an ESG dataset, a colleague's
spreadsheet) and drop it in. This maps that file's columns onto our record schema,
so you don't have to hand-build the CSV.

Matching is case-insensitive and alias-aware (e.g. "# Employees", "Headcount",
"Employee Count" all map to ``employees``). Columns already named like our schema
pass through untouched. For anything unusual, pass a custom ``mapping`` of
``{source_header: our_field}``.
"""
from __future__ import annotations

import csv
from typing import Iterable, Optional

from .base import DataSource
from ..models import Company

# our canonical fields (anything already named like these passes straight through)
_OUR_FIELDS = {f for f in Company.__dataclass_fields__}  # type: ignore[attr-defined]

# common provider headers (lowercased) -> our field. Generous on purpose.
_ALIASES = {
    "company": "name", "company name": "name", "account name": "name",
    "organization": "name", "organization name": "name", "name": "name",
    "website": "domain", "company website": "domain", "website url": "domain",
    "domain": "domain", "company domain": "domain", "url": "domain",
    "country": "country", "company country": "country", "hq country": "country",
    "headquarters country": "country", "location": "country", "region": "country",
    "industry": "sector", "company industry": "sector", "sector": "sector",
    "# employees": "employees", "employees": "employees", "employee count": "employees",
    "headcount": "employees", "number of employees": "employees", "num employees": "employees",
    "annual revenue": "revenue_eur", "revenue": "revenue_eur", "revenue (eur)": "revenue_eur",
    "turnover": "revenue_eur",
    "# locations": "num_sites", "number of locations": "num_sites", "sites": "num_sites",
    "number of retail locations": "num_sites", "locations": "num_sites",
    "number of sites": "num_sites",
    "subsidiary of": "parent_company", "parent company": "parent_company",
    "parent": "parent_company", "ultimate parent": "parent_company",
    "title": "contact_roles", "job title": "contact_roles", "primary title": "contact_roles",
    "contact title": "contact_roles", "contact_roles": "contact_roles",
}

# presets layer constants on top of the alias map (e.g. SBTi membership implies a target).
_PRESETS = {
    "generic": {"columns": {}, "constants": {}},
    "apollo": {"columns": {}, "constants": {}},
    "cognism": {"columns": {}, "constants": {}},
    "sbti": {"columns": {}, "constants": {
        "sbti_committed": "true", "has_net_zero_target": "true",
    }},
}


class ProviderCSVDataSource(DataSource):
    def __init__(self, path: str, preset: Optional[str] = None, mapping: Optional[dict] = None):
        spec = _PRESETS.get((preset or "generic").lower(), _PRESETS["generic"])
        # precedence: explicit custom mapping > preset columns > built-in aliases
        self.columns = {**_ALIASES, **spec["columns"]}
        if mapping:
            self.columns.update({k.lower(): v for k, v in mapping.items()})
        self.constants = dict(spec["constants"])
        self.path = path

    def fetch(self) -> Iterable[dict]:
        with open(self.path, newline="", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                yield self._map(row)

    def _map(self, row: dict) -> dict:
        out = dict(self.constants)
        for header, value in row.items():
            if header is None:
                continue
            key = header.strip().lower()
            target = self.columns.get(key) or (key if key in _OUR_FIELDS else None)
            if target and value not in (None, ""):
                # if several source columns map to contact_roles, keep them all
                if target == "contact_roles" and out.get(target):
                    out[target] = f"{out[target]};{value}"
                else:
                    out[target] = value
        return out
