"""Core data types for the GTM lead-qualification module.

Two things live here:
  * ``Company``  - the normalised input record the qualifier reasons over.
  * ``QualificationResult`` - the structured, explainable output the AI HUB consumes.

Everything is plain ``dataclasses`` (standard library) so the module has no
runtime dependencies and is trivial for the orchestrator to import.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Optional


class Verdict(str, Enum):
    """The decision the qualifier reaches for a company."""
    QUALIFIED = "QUALIFIED"        # clears the ICP fit filters -> pursue
    NURTURE = "NURTURE"            # fits, but almost no buying signals yet
    DISQUALIFIED = "DISQUALIFIED"  # known to fail a hard fit filter
    DROP = "DROP"                  # excluded (customer, competitor, suppressed, duplicate)
    NEEDS_REVIEW = "NEEDS_REVIEW"  # too little data to decide -> enrich and re-run


class Tier(str, Enum):
    """Priority band for QUALIFIED companies, driven by the intent score."""
    A = "A"
    B = "B"
    C = "C"
    NONE = "-"


# ---- small parsing helpers (tolerant of blanks / mixed casing) ----
def _to_bool(v) -> Optional[bool]:
    if v is None:
        return None
    s = str(v).strip().lower()
    if s == "":
        return None
    if s in ("true", "yes", "y", "1"):
        return True
    if s in ("false", "no", "n", "0"):
        return False
    return None


def _to_int(v) -> Optional[int]:
    s = (str(v).strip() if v is not None else "")
    if s == "":
        return None
    try:
        f = float(s)
    except (ValueError, TypeError):
        return None
    if not math.isfinite(f):          # reject inf / nan
        return None
    try:
        return int(f)
    except (ValueError, OverflowError):
        return None


def _to_float(v) -> Optional[float]:
    s = (str(v).strip() if v is not None else "")
    if s == "":
        return None
    try:
        f = float(s)
    except (ValueError, TypeError):
        return None
    return f if math.isfinite(f) else None   # reject inf / nan


def _to_roles(v) -> list[str]:
    if not v:
        return []
    raw = str(v).replace(",", ";")
    return [r.strip() for r in raw.split(";") if r.strip()]


def normalise_domain(value) -> str:
    """The one canonical domain key, used everywhere a domain is compared.

    Strips protocol, a leading www, any path or query, and trailing slashes:
    'http://www.volvogroup.com/en' -> 'volvogroup.com'. Written once here
    because four hand-rolled copies had already drifted apart, and one of them
    (missing the protocol strip) silently stopped contacts matching any company
    sourced from Apollo, whose website fields arrive as full URLs.
    """
    d = str(value or "").strip().lower()
    for prefix in ("http://", "https://"):
        if d.startswith(prefix):
            d = d[len(prefix):]
    if d.startswith("www."):
        d = d[4:]
    for sep in ("/", "?", "#"):
        if sep in d:
            d = d.split(sep, 1)[0]
    return d


@dataclass
class Company:
    """A prospect company, normalised from whatever data source supplied it."""
    id: str
    name: str
    domain: str
    country: Optional[str] = None
    sector: Optional[str] = None
    employees: Optional[int] = None
    revenue_eur: Optional[float] = None
    num_sites: Optional[int] = None
    has_net_zero_target: Optional[bool] = None
    sbti_committed: Optional[bool] = None
    published_esg_report: Optional[bool] = None
    eu_ets_installation: Optional[bool] = None
    # Measured carbon cost pressure for this company's sector and country,
    # from EEA EU ETS data. Sector level, never a claim about this company.
    ets_sector_pressure: Optional[dict] = None
    cbam_exposed: Optional[bool] = None
    num_sustainability_roles: Optional[int] = None
    recent_sustainability_hire: Optional[bool] = None
    cdp_discloser: Optional[bool] = None   # responds to CDP disclosure
    cdp_score: Optional[str] = None        # CDP band, A down to D-
    cdp_requested_not_disclosed: Optional[bool] = None
    parent_company: Optional[str] = None   # group parent, used for climate lookups
    is_existing_customer: Optional[bool] = None
    is_competitor_customer: Optional[bool] = None
    contact_roles: list[str] = field(default_factory=list)

    @property
    def domain_key(self) -> str:
        """Normalised domain used for de-duplication and suppression matching."""
        return normalise_domain(self.domain)

    @classmethod
    def from_record(cls, rec: dict) -> "Company":
        """Build a Company from a raw dict (e.g. a CSV row or a Cognism payload).

        Unknown / blank fields become ``None`` rather than guessed values, so the
        qualifier can tell "fails the rule" apart from "we don't know yet".
        """
        g = rec.get
        return cls(
            id=str(g("id") or g("domain") or g("name") or "").strip(),
            name=str(g("name") or "").strip(),
            domain=str(g("domain") or "").strip(),
            country=(str(g("country")).strip() or None) if g("country") else None,
            sector=(str(g("sector")).strip() or None) if g("sector") else None,
            employees=_to_int(g("employees")),
            revenue_eur=_to_float(g("revenue_eur")),
            num_sites=_to_int(g("num_sites")),
            has_net_zero_target=_to_bool(g("has_net_zero_target")),
            sbti_committed=_to_bool(g("sbti_committed")),
            published_esg_report=_to_bool(g("published_esg_report")),
            eu_ets_installation=_to_bool(g("eu_ets_installation")),
            ets_sector_pressure=(g("ets_sector_pressure")
                                 if isinstance(g("ets_sector_pressure"), dict) else None),
            cbam_exposed=_to_bool(g("cbam_exposed")),
            num_sustainability_roles=_to_int(g("num_sustainability_roles")),
            recent_sustainability_hire=_to_bool(g("recent_sustainability_hire")),
            cdp_discloser=_to_bool(g("cdp_discloser")),
            cdp_score=(str(g("cdp_score")).strip().upper() or None) if g("cdp_score") else None,
            cdp_requested_not_disclosed=_to_bool(g("cdp_requested_not_disclosed")),
            parent_company=(str(g("parent_company")).strip() or None) if g("parent_company") else None,
            is_existing_customer=_to_bool(g("is_existing_customer")),
            is_competitor_customer=_to_bool(g("is_competitor_customer")),
            contact_roles=_to_roles(g("contact_roles")),
        )


@dataclass
class QualificationResult:
    """The explainable output for one company. Designed to be written straight
    to HubSpot properties or returned to the AI HUB as JSON."""
    company_id: str
    name: str
    domain: str
    verdict: Verdict
    tier: Tier
    priority_score: float          # 0-100 intent score (0 unless QUALIFIED/NURTURE)
    confidence: float              # 0-1 data completeness
    recommended_segment: Optional[str]
    next_action: str
    reason_codes: list[str]        # machine-readable, e.g. "FIT_SIZE_ENTERPRISE"
    reasons: list[str]             # human-readable explanations
    failed_filters: list[str]      # which hard filters failed (if any)
    evaluated_at: str              # ISO-8601 UTC timestamp
    # How priority_score was reached: per-signal contributions, the formula and
    # the assumptions behind it. The HUB never shows a figure without this.
    score_breakdown: dict = field(default_factory=dict)

    @property
    def domain_key(self) -> str:
        return normalise_domain(self.domain)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["verdict"] = self.verdict.value
        d["tier"] = self.tier.value
        return d
