"""CDP signal source: environmental disclosure and scoring.

CDP runs the largest corporate environmental disclosure system, with over 22,000
companies responding annually and scores from A down to D minus.

ACCESS, and how it differs from SBTi:

  SBTi publishes a full company list free, no login, so that connector can point
  straight at a downloaded file. CDP is not the same. Public corporate scores and
  the A Lists are viewable on cdp.net, but the full dataset is a licensed product
  and the free Open Data Portal covers cities, states and regions rather than
  companies.

  This source therefore reads a file you have obtained legitimately: a licensed
  export, or a permitted download from the scores pages. It does not scrape the
  CDP site, which would breach their terms and is the practice this project has
  avoided throughout.

WHAT THE SIGNAL MEANS, which is worth a conversation rather than an assumption:

  A company that discloses to CDP is already measuring and reporting, so the
  underlying pain is proven rather than guessed. That is the default reading, and
  any disclosure earns the points.

  There is a second, more interesting reading. A company that discloses and
  scores badly is trying and struggling, which may be a stronger prospect than one
  scoring an A that has already solved the problem. Set ``mode="gap"`` to weight
  it that way. It is a hypothesis, not an established fact, so it is not the
  default.
"""
from __future__ import annotations

from .names import normalise, loose_match
from .tabular import read_table
from .sbti import _find_column

_NAME_CANDIDATES = ("company name", "company_name", "organization", "organisation",
                    "account name", "company", "name")
_SCORE_HINTS = (("climate", "change", "score"), ("cdp", "score"), ("score",),
                ("climate", "score"), ("rating",))

# CDP bands, best to worst. F means requested but did not disclose.
_BAND_ORDER = ["A", "A-", "B", "B-", "C", "C-", "D", "D-", "F"]
_LEADERSHIP = {"A", "A-"}
_MANAGEMENT = {"B", "B-"}
_AWARENESS = {"C", "C-"}
_DISCLOSURE = {"D", "D-"}


def _clean_score(value) -> str | None:
    """Normalise a score cell to a band, or None if it is not one."""
    if value is None:
        return None
    s = str(value).strip().upper().replace("\u2212", "-")
    if not s:
        return None
    # tolerate forms such as 'A List', 'Score: B-', 'a-'
    s = s.replace("LIST", "").replace("SCORE", "").replace(":", "").strip()
    if s in _BAND_ORDER:
        return s
    if s and s[0] in "ABCDF":
        candidate = s[:2] if len(s) > 1 and s[1] == "-" else s[0]
        if candidate in _BAND_ORDER:
            return candidate
    return None


class CDPSignalSource:
    name = "cdp"

    def __init__(self, path: str, *, name_column: str | None = None,
                 score_column: str | None = None, mode: str = "disclosure",
                 fuzzy: bool = False, aliases: dict | None = None):
        if mode not in ("disclosure", "gap"):
            raise ValueError("mode must be 'disclosure' or 'gap'")
        headers, rows = read_table(path)
        self.path = path
        self.mode = mode
        self.fuzzy = fuzzy
        self.aliases = {normalise(k): normalise(v) for k, v in (aliases or {}).items()}

        self.name_column = name_column or _find_column(headers, _NAME_CANDIDATES)
        if not self.name_column:
            raise ValueError(
                f"Could not find a company-name column in {path}. "
                f"Headers seen: {headers[:12]}. Pass name_column=... to set it."
            )
        self.score_column = score_column or _find_column(headers, (), _SCORE_HINTS)

        self._index = {}
        for row in rows:
            key = normalise(row.get(self.name_column, ""))
            if key and key not in self._index:
                self._index[key] = row
        self._keys = list(self._index)

    def __len__(self) -> int:
        return len(self._index)

    def describe(self) -> str:
        base = (f"CDP: {len(self._index)} companies from {self.path} "
                f"(name column '{self.name_column}'")
        base += (f", score column '{self.score_column}'" if self.score_column
                 else ", no score column found, disclosure only")
        return base + f", mode '{self.mode}')"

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
        if row is None:
            return {}

        out = {"cdp_discloser": "true"}
        band = _clean_score(row.get(self.score_column)) if self.score_column else None
        if band:
            out["cdp_score"] = band
            # 'F' means requested but did not disclose, so it is not evidence of
            # an active programme and should not earn the disclosure signal.
            if band == "F":
                out.pop("cdp_discloser", None)
                out["cdp_requested_not_disclosed"] = "true"
        return out


def maturity_gap(band: str | None) -> str | None:
    """Plain reading of a CDP band, for use as an outreach angle.

    Returned as context for a human, never asserted to a recipient.
    """
    if not band:
        return None
    if band in _LEADERSHIP:
        return ("Scores at CDP leadership level, so measurement is mature. Angle is "
                "efficiency and audit readiness rather than getting started.")
    if band in _MANAGEMENT:
        return ("Scores at management level, so data exists but depth is limited. "
                "Angle is closing gaps in site level coverage.")
    if band in _AWARENESS:
        return ("Scores at awareness level, so they are reporting without strong "
                "underlying data. This is the clearest fit for the platform.")
    if band in _DISCLOSURE:
        return ("Scores at disclosure level, so they answer but with little data "
                "behind it. Strong need, likely manual process today.")
    return ("Was asked to disclose and did not, so the pressure exists without a "
            "process behind it yet.")
