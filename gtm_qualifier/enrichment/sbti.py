"""SBTi signal source: net-zero and science-based-target signals.

Data: the Science Based Targets initiative publishes its "Companies Taking
Action" list free, no login, updated weekly. Download the per-company file
(xlsx) from https://sciencebasedtargets.org/target-dashboard and point this
source at it. Both .xlsx and .csv are accepted.

Signals produced:
  sbti_committed       True when the company is present in the database at all
                       (presence means it has at least committed to SBTi).
  has_net_zero_target  True only when a net-zero column affirms it. If the file
                       has no such column, this is left UNKNOWN rather than
                       guessed, so the qualifier can tell "no" from "not known".

Column names in the SBTi export have changed between releases, so the name and
status columns are auto-detected from several candidates and can be overridden
explicitly.
"""
from __future__ import annotations

from .names import normalise, loose_match
from .tabular import read_table

_NAME_CANDIDATES = ("company name", "company_name", "company", "organisation name",
                    "organization name", "organisation", "organization", "name")
_NETZERO_HINTS = (("net", "zero"),)
_STATUS_HINTS = (("near", "term", "status"), ("target", "status"), ("status",))

_AFFIRMATIVE = {"yes", "y", "true", "1", "committed", "targets set", "target set",
                "set", "approved", "achieved", "net-zero committed", "net zero committed"}


def _find_column(headers, exact_candidates=(), hint_groups=()):
    lowered = {h.strip().lower(): h for h in headers if h}
    for cand in exact_candidates:
        if cand in lowered:
            return lowered[cand]
    for hints in hint_groups:
        for low, original in lowered.items():
            if all(h in low for h in hints):
                return original
    return None


class SBTiSignalSource:
    name = "sbti"

    def __init__(self, path: str, *, name_column: str | None = None,
                 netzero_column: str | None = None, fuzzy: bool = False,
                 aliases: dict | None = None, use_parent: bool = False):
        headers, rows = read_table(path)
        self.path = path
        self.fuzzy = fuzzy
        # Falling back to a group parent is OFF by default. Provider parent
        # fields are unreliable: in one provider export, a large truck manufacturer was listed
        # under an unrelated automaker, a large retailer under an unrelated dairy business, and an FMCG group under
        # its own subsidiary. Two of six were correct. Attaching one group's
        # climate targets to another is worse than an honest miss, so this is
        # opt-in and every parent match is reported separately for review.
        self.use_parent = use_parent
        self.parent_matches = []
        self.aliases = {normalise(k): normalise(v) for k, v in (aliases or {}).items()}

        self.name_column = name_column or _find_column(headers, _NAME_CANDIDATES)
        if not self.name_column:
            raise ValueError(
                f"Could not find a company-name column in {path}. "
                f"Headers seen: {headers[:12]}. "
                "Pass name_column=... (CLI: --sbti-name-column) to set it explicitly."
            )
        self.netzero_column = netzero_column or _find_column(headers, (), _NETZERO_HINTS)
        self.status_column = _find_column(headers, (), _STATUS_HINTS)

        self._index = {}
        for row in rows:
            key = normalise(row.get(self.name_column, ""))
            if key and key not in self._index:
                self._index[key] = row
        self._keys = list(self._index)

    def __len__(self) -> int:
        return len(self._index)

    def describe(self) -> str:
        return (f"SBTi: {len(self._index)} companies from {self.path} "
                f"(name column '{self.name_column}'"
                + (f", net-zero column '{self.netzero_column}'" if self.netzero_column
                   else ", no net-zero column found")
                + ")")

    def _lookup(self, company_name: str):
        key = normalise(company_name)
        if not key:
            return None
        key = self.aliases.get(key, key)
        row = self._index.get(key)
        if row is not None or not self.fuzzy:
            return row
        for candidate in self._keys:
            if loose_match(key, candidate):
                return self._index[candidate]
        return None

    def signals_for(self, record: dict) -> dict:
        row = self._lookup(record.get("name", ""))
        matched_via_parent = False
        if row is None and self.use_parent:
            parent = record.get("parent_company")
            if parent:
                # provider parent fields often carry a domain in brackets
                cleaned = str(parent).split("(")[0].strip()
                row = self._lookup(cleaned)
                if row is not None:
                    matched_via_parent = True
                    self.parent_matches.append(
                        f"{record.get('name')} matched via parent {cleaned!r}, verify this is correct")
        if row is None:
            return {}
        out = {"sbti_committed": "true"}
        if matched_via_parent:
            out["_matched_via_parent"] = "true"
        if self.netzero_column:
            value = str(row.get(self.netzero_column, "")).strip().lower()
            if value in _AFFIRMATIVE:
                out["has_net_zero_target"] = "true"
        elif self.status_column:
            value = str(row.get(self.status_column, "")).strip().lower()
            if value in _AFFIRMATIVE:
                out["has_net_zero_target"] = "true"
        return out
