"""The rules engine: pure functions that inspect a Company against the ICPConfig.

Each hard filter returns a ``Check`` with one of three statuses:
  * PASS    - the company clearly meets the rule
  * FAIL    - the company clearly breaks the rule  -> disqualify
  * UNKNOWN - we don't have the data to decide      -> may trigger NEEDS_REVIEW

Separating UNKNOWN from FAIL is the key design choice: a missing data point must
never be silently treated as a failure, or we'd discard good prospects we simply
haven't enriched yet.
"""
from __future__ import annotations

from dataclasses import dataclass

from .config import ICPConfig, SEGMENT_RULES, DEFAULT_SEGMENT
from .models import Company

PASS, FAIL, UNKNOWN = "PASS", "FAIL", "UNKNOWN"


@dataclass
class Check:
    name: str       # filter name, e.g. "geography"
    status: str     # PASS | FAIL | UNKNOWN
    code: str       # machine-readable reason code
    reason: str     # human-readable explanation


# ---------------- hard fit filters ----------------
def check_geography(c: Company, cfg: ICPConfig) -> Check:
    if not c.country:
        return Check("geography", UNKNOWN, "GEO_UNKNOWN", "Country unknown")
    if c.country.strip().lower() in cfg.europe:
        return Check("geography", PASS, "FIT_GEO_EUROPE", f"In target region ({c.country})")
    return Check("geography", FAIL, "FAIL_GEO_NON_EUROPE", f"Outside target region ({c.country})")


def check_sector(c: Company, cfg: ICPConfig) -> Check:
    if not c.sector:
        return Check("sector", UNKNOWN, "SECTOR_UNKNOWN", "Sector unknown")
    s = c.sector.lower()
    if any(k in s for k in cfg.industrial_keywords):
        return Check("sector", PASS, "FIT_SECTOR_INDUSTRIAL", f"Target sector ({c.sector})")
    return Check("sector", FAIL, "FAIL_SECTOR", f"Outside target sector ({c.sector})")


def check_size(c: Company, cfg: ICPConfig) -> Check:
    if c.employees is None and c.revenue_eur is None:
        return Check("size", UNKNOWN, "SIZE_UNKNOWN", "Size unknown (no employees or revenue)")
    if c.employees is not None and c.employees >= cfg.min_employees:
        return Check("size", PASS, "FIT_SIZE_ENTERPRISE", f"{c.employees:,} employees")
    if c.revenue_eur is not None and c.revenue_eur >= cfg.min_revenue_eur:
        return Check("size", PASS, "FIT_SIZE_ENTERPRISE", f"\u20ac{c.revenue_eur:,.0f} turnover")
    return Check("size", FAIL, "FAIL_SIZE_BELOW_THRESHOLD", "Below enterprise / CSRD threshold")


def check_persona(c: Company, cfg: ICPConfig) -> Check:
    if not c.contact_roles:
        return Check("persona", UNKNOWN, "PERSONA_UNKNOWN", "No contacts on record")
    roles = " ; ".join(c.contact_roles).lower()
    if any(k in roles for k in cfg.persona_keywords):
        return Check("persona", PASS, "FIT_PERSONA_PRESENT", "Reachable target persona on record")
    return Check("persona", FAIL, "FAIL_NO_TARGET_PERSONA", "No reachable target persona")


# ---------------- exclusions ----------------
def check_exclusions(c: Company, cfg: ICPConfig, suppression) -> list[tuple[str, str]]:
    """Relationships that remove a company from assessment entirely.

    Whether a relationship excludes is now a setting rather than a rule. A
    company that is not excluded still gets a relationship marker from
    ``relationship_markers`` below, so it can be scored and ranked while still
    being routed to the right team.
    """
    out: list[tuple[str, str]] = []
    if cfg.exclude_existing_customers and c.is_existing_customer:
        out.append(("EXCLUDED_EXISTING_CUSTOMER", "Already a customer"))
    if cfg.exclude_competitor_customers and c.is_competitor_customer:
        out.append(("EXCLUDED_COMPETITOR_CUSTOMER", "Using a competitor"))
    if (cfg.exclude_suppressed and suppression is not None and c.domain_key
            and suppression.contains(c.domain_key)):
        out.append(("EXCLUDED_SUPPRESSED", "On do-not-contact / suppression list"))
    return out


def relationship_markers(c: Company, cfg: ICPConfig) -> list[tuple[str, str]]:
    """Relationships worth recording on a company that was NOT excluded.

    These do not affect the score. They exist so a scored existing client is
    never mistaken for a cold prospect further down the pipeline.
    """
    out: list[tuple[str, str]] = []
    if c.is_existing_customer and not cfg.exclude_existing_customers:
        out.append(("RELATIONSHIP_EXISTING_CUSTOMER",
                    "Existing client, scored for expansion rather than acquisition"))
    if c.is_competitor_customer and not cfg.exclude_competitor_customers:
        out.append(("RELATIONSHIP_COMPETITOR_CUSTOMER",
                    "Currently using a competitor, a switch opportunity"))
    return out


# ---------------- intent scoring ----------------
def score_signals(c: Company, cfg: ICPConfig) -> tuple[float, list[str], list[str]]:
    """Return (score 0-100, signal codes, human reasons). Weights sum to 100.

    Also records a per-signal breakdown on ``score_signals.last_breakdown`` so the
    caller can show how the number was reached. The HUB requires every estimated
    figure to carry its derivation, and a priority score is an estimate.
    """
    w = cfg.signal_weights
    score = 0.0
    codes: list[str] = []
    reasons: list[str] = []
    contributions: list[dict] = []

    def _record(key, label, points, present, detail=""):
        contributions.append({
            "signal": key,
            "label": label,
            "weight": round(float(w.get(key, 0)), 2),
            "points_awarded": round(float(points), 2),
            "present": bool(present),
            "detail": detail,
        })

    def add(cond, key, code, label):
        nonlocal score
        if cond:
            score += w[key]
            codes.append(code)
            reasons.append(label)
            _record(key, label, w[key], True)
        else:
            _record(key, label, 0, False)

    add(c.sbti_committed, "sbti", "SIGNAL_SBTI", "Committed science-based target (SBTi)")
    add(c.has_net_zero_target, "net_zero", "SIGNAL_NET_ZERO", "Public net-zero commitment")
    add(c.published_esg_report, "esg_report", "SIGNAL_ESG_REPORT", "Publishes an ESG report")
    add(c.eu_ets_installation, "eu_ets", "SIGNAL_EU_ETS", "Operates an EU ETS installation")

    # Measured carbon cost pressure for the sector and country. Scales with the
    # allowance deficit: a sector still covered by free allocation feels little
    # of the carbon price, one buying most of its allowances feels all of it.
    pressure = c.ets_sector_pressure or None
    if pressure and w.get("ets_pressure"):
        ratio = float(pressure.get("deficit_ratio") or 0)
        awarded = w["ets_pressure"] * ratio
        if awarded > 0:
            score += awarded
            codes.append("SIGNAL_ETS_PRESSURE")
            label = (f"{pressure['sector_group'].title()} sector in "
                     f"{pressure['country_code']} bought {ratio:.0%} of its "
                     f"allowances on the market")
            reasons.append(label)
            _record("ets_pressure", label, awarded, True, pressure.get("derivation", ""))
        else:
            _record("ets_pressure", "Carbon cost pressure for the sector", 0, False,
                    "free allocation still covers this sector's emissions")
    else:
        _record("ets_pressure", "Carbon cost pressure for the sector", 0, False,
                "no EEA ETS data for this country and sector")
    add(c.cbam_exposed, "cbam", "SIGNAL_CBAM", "CBAM-exposed goods")
    add(c.recent_sustainability_hire, "recent_hire", "SIGNAL_RECENT_HIRE", "Recent sustainability hire")

    if c.num_sustainability_roles:
        awarded = w["sust_roles"] * min(c.num_sustainability_roles, 3) / 3
        score += awarded
        codes.append("SIGNAL_SUST_ROLES")
        label = f"{c.num_sustainability_roles} sustainability/ESG role(s)"
        reasons.append(label)
        _record("sust_roles", label, awarded, True,
                f"scaled: weight x min(roles,3)/3 = {w['sust_roles']} x "
                f"{min(c.num_sustainability_roles, 3)}/3")
    else:
        _record("sust_roles", "Sustainability team depth", 0, False,
                "no role count on record")
    _cdp_before = score
    if c.cdp_discloser and w.get("cdp"):
        if cfg.cdp_mode == "gap":
            # weaker band, greater unmet need
            band_weight = {"A": 0.3, "A-": 0.4, "B": 0.6, "B-": 0.7,
                           "C": 1.0, "C-": 1.0, "D": 0.9, "D-": 0.9}
            factor = band_weight.get((c.cdp_score or "").upper(), 0.8)
        else:
            factor = 1.0
        score += w["cdp"] * factor
        codes.append("SIGNAL_CDP_DISCLOSER")
        label = f"Discloses to CDP (score {c.cdp_score})" if c.cdp_score else "Discloses to CDP"
        reasons.append(label)
        _record("cdp", label, score - _cdp_before, True,
                f"mode '{cfg.cdp_mode}', band {c.cdp_score or 'unknown'}")

    if c.num_sites:
        awarded = w["footprint"] * min(c.num_sites, 50) / 50
        score += awarded
        codes.append("SIGNAL_FOOTPRINT")
        label = f"{c.num_sites} site(s) - energy footprint"
        reasons.append(label)
        _record("footprint", label, awarded, True,
                f"scaled: weight x min(sites,50)/50 = {w['footprint']} x "
                f"{min(c.num_sites, 50)}/50")
    else:
        _record("footprint", "Number of sites", 0, False, "no site count on record")

    total = round(score, 1)
    score_signals.last_breakdown = {
        "total": total,
        "formula": ("sum of points awarded per signal, each capped at its weight; "
                    "weights are set in ICPConfig.signal_weights and total 100"),
        "max_possible": round(sum(float(v) for v in w.values()), 1),
        # Signals with a public or licensed source today. Company-level eu_ets
        # is left out: it has no obtainable source (see ICPConfig.signal_weights).
        "max_reachable_today": round(
            sum(float(v) for k, v in w.items()
                if k in ("sbti", "net_zero", "cbam", "cdp", "ets_pressure")), 1),
        "contributions": contributions,
        "assumptions": [
            "Signals come from public or licensed sources, not from inference, "
            "unless a contribution says otherwise in its detail field.",
            "A signal that is absent scores zero. Absence is not evidence against "
            "the company, only a lack of evidence for it.",
            "Tier thresholds are configuration, not derived: "
            f"A at {cfg.tier_a_min}, B at {cfg.tier_b_min}, C at {cfg.tier_c_min}.",
        ],
    }
    return total, codes, reasons


def segment_for(sector: str | None, cfg: ICPConfig) -> str | None:
    if not sector:
        return None
    s = sector.lower()
    for keywords, label in SEGMENT_RULES:
        if any(k in s for k in keywords):
            return label
    return DEFAULT_SEGMENT
