"""EU ETS / UK ETS installation signal.

Two modes, and the difference matters:

  1. FROM A FILE (real data). The EU Transaction Log publishes installation and
     account data for EU ETS. Export it to CSV, point this at it, and companies
     are matched by name. This is evidence.

  2. FROM SECTOR (inference, opt-in). EU ETS covers combustion installations
     above 20MW plus cement, lime, glass, ceramics, pulp and paper, refineries,
     coke, metals and bulk chemicals. A large European company in one of those
     sectors almost certainly operates a covered installation. That is a strong
     inference, not a fact, so it is off by default and every hit it produces is
     labelled inferred in the enrichment report.

Never mix the two silently: mode 2 exists so the highest-weighted signal is not
permanently blank, not to manufacture certainty.
"""
from __future__ import annotations

from .names import normalise
from .tabular import read_table
from .sbti import _find_column

_NAME_CANDIDATES = ("account holder name", "installation name", "company name",
                    "company", "operator", "operator name", "name")

# Sectors covered by the EU ETS / UK ETS stationary-installation scope.
_ETS_SECTORS = (
    "steel", "iron", "metallurg", "cement", "lime", "glass", "ceramic",
    "paper", "pulp", "refin", "petrochemical", "chemical", "aluminium",
    "aluminum", "power", "electricity", "utilit", "energy generation",
    "mining", "coke",
)

# EU/EEA plus the UK (which runs its own equivalent scheme post-Brexit).
_ETS_COUNTRIES = {
    "austria", "at", "belgium", "be", "bulgaria", "bg", "croatia", "hr",
    "cyprus", "cy", "czechia", "czech republic", "cz", "denmark", "dk",
    "estonia", "ee", "finland", "fi", "france", "fr", "germany", "de",
    "greece", "gr", "hungary", "hu", "ireland", "ie", "italy", "it",
    "latvia", "lv", "lithuania", "lt", "luxembourg", "lu", "malta", "mt",
    "netherlands", "nl", "poland", "pl", "portugal", "pt", "romania", "ro",
    "slovakia", "sk", "slovenia", "si", "spain", "es", "sweden", "se",
    "norway", "no", "iceland", "is", "liechtenstein", "li",
    "united kingdom", "uk", "gb", "great britain",
}


class ETSFileSignalSource:
    """Mode 1: match against a real EUTL export."""
    name = "eu_ets"

    def __init__(self, path: str, name_column: str | None = None):
        headers, rows = read_table(path)
        self.path = path
        self.name_column = name_column or _find_column(headers, _NAME_CANDIDATES)
        if not self.name_column:
            raise ValueError(
                f"Could not find an operator/company name column in {path}. "
                f"Headers seen: {headers[:12]}. Pass --ets-name-column to set it."
            )
        self._index = set()
        for row in rows:
            key = normalise(row.get(self.name_column, ""))
            if key:
                self._index.add(key)

    def describe(self) -> str:
        return (f"EU ETS: {len(self._index)} operators from {self.path} "
                f"(name column '{self.name_column}')")

    def signals_for(self, record: dict) -> dict:
        if normalise(record.get("name", "")) in self._index:
            return {"eu_ets_installation": "true"}
        return {}


class ETSSectorInference:
    """Mode 2: infer from sector and country. Opt-in, reported as inferred."""
    name = "eu_ets_inferred"
    inferred = True

    def describe(self) -> str:
        return "EU ETS: INFERRED from sector and country (not verified data)"

    def signals_for(self, record: dict) -> dict:
        sector = str(record.get("sector") or "").lower()
        country = str(record.get("country") or "").strip().lower()
        if not sector or country not in _ETS_COUNTRIES:
            return {}
        if any(k in sector for k in _ETS_SECTORS):
            return {"eu_ets_installation": "true"}
        return {}
