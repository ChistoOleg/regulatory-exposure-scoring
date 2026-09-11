"""The ICP (Ideal Customer Profile) configuration.

This is the *tunable* heart of the module - change the values here to retune who
qualifies, without touching the rules engine. Keeping it as data (not code) is
deliberate: a future version can load these from a YAML/DB so non-engineers can
adjust the ICP.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# Target region: EU + EEA + UK + Switzerland. Stored lowercased; both common
# country names and ISO-2 codes are included so messy data still matches.
EUROPE = {
    "austria", "at", "belgium", "be", "bulgaria", "bg", "croatia", "hr",
    "cyprus", "cy", "czechia", "czech republic", "cz", "denmark", "dk",
    "estonia", "ee", "finland", "fi", "france", "fr", "germany", "de",
    "greece", "gr", "hungary", "hu", "ireland", "ie", "italy", "it",
    "latvia", "lv", "lithuania", "lt", "luxembourg", "lu", "malta", "mt",
    "netherlands", "nl", "poland", "pl", "portugal", "pt", "romania", "ro",
    "slovakia", "sk", "slovenia", "si", "spain", "es", "sweden", "se",
    "norway", "no", "iceland", "is", "liechtenstein", "li",
    "switzerland", "ch", "united kingdom", "uk", "gb", "great britain",
}

# Energy/emissions-intensive industrial sectors. Substring match (lowercased),
# so "Food & Beverage Manufacturing" matches on "manufactur".
INDUSTRIAL_KEYWORDS = {
    "manufactur", "industrial", "steel", "metal", "cement", "building materials",
    "construction materials", "chemical", "glass", "automotive", "machinery",
    "food & beverage", "food and beverage", "fmcg", "paper", "pulp", "plastic",
    "polymer", "mining", "fabricat", "processing", "heavy ind", "pharma",
}

# Roles that signal a reachable buyer / influencer for an energy-sustainability sale.
PERSONA_KEYWORDS = {
    "sustainab", "esg", "facilit", "energy", "operation", "cfo", "finance",
    "procurement", "plant", "environment", "carbon", "decarbon", "ehs", "hse",
}

# Known competitors (for future tech-detection; exclusion currently uses the
# is_competitor_customer flag on the record).
DEFAULT_COMPETITORS = {"greenly", "watershed", "persefoni", "sweep", "normative", "plan a"}

# Ordered (keywords -> segment label). First match wins; feeds Phase 2 content.
SEGMENT_RULES = [
    (("steel", "metal", "mining"), "Heavy Industry / Metals"),
    (("cement", "building materials", "construction materials", "glass"), "Building Materials"),
    (("chemical", "polymer", "plastic"), "Chemicals"),
    (("food", "beverage", "fmcg"), "FMCG / Food & Beverage"),
    (("automotive",), "Automotive"),
    (("pharma",), "Pharma Manufacturing"),
    (("paper", "pulp"), "Paper & Packaging"),
    (("machinery", "manufactur", "fabricat", "industrial", "processing"), "Industrial Manufacturing"),
]
DEFAULT_SEGMENT = "Industrial (other)"


@dataclass
class ICPConfig:
    """All tunable thresholds and reference sets for the qualifier."""
    # Which relationships remove a company from assessment entirely.
    #
    # Set to False, the company is still filtered, scored and ranked; it simply
    # carries a relationship marker so it can be routed correctly. Existing
    # clients are scored by default because keeping them invisible hides the
    # installed base and any expansion opportunity in it.
    #
    # Suppression stays True. That list is a compliance control (do-not-contact),
    # not a commercial preference, so it should not be switched off casually.
    exclude_existing_customers: bool = False
    exclude_competitor_customers: bool = False
    exclude_suppressed: bool = True

    # Size filter - aligned with CSRD scope (>1,000 employees OR >EUR 450m turnover).
    min_employees: int = 1000
    min_revenue_eur: float = 450_000_000

    europe: set = field(default_factory=lambda: set(EUROPE))
    industrial_keywords: set = field(default_factory=lambda: set(INDUSTRIAL_KEYWORDS))
    persona_keywords: set = field(default_factory=lambda: set(PERSONA_KEYWORDS))
    competitors: set = field(default_factory=lambda: set(DEFAULT_COMPETITORS))

    # Intent-signal weights - sum to 100 so the raw score *is* the 0-100 score.
    signal_weights: dict = field(default_factory=lambda: {
        "sbti": 20,         # committed science-based target
        "net_zero": 12,     # public net-zero commitment
        "esg_report": 10,   # already publishes an ESG report (manual pain)
        # Company level ETS permit data has no source we can obtain today, so it
        # carries a small weight: it counts if someone supplies it, and does not
        # hold back the score when nobody can. The measured sector pressure below
        # replaces it as the working regulatory signal.
        "eu_ets": 5,
        "ets_pressure": 12, # measured carbon cost pressure, EEA data
        "cbam": 10,         # CBAM-exposed goods
        "recent_hire": 8,   # recent sustainability hire (timing)
        "sust_roles": 12,   # depth of sustainability team (scaled, cap 3)
        "footprint": 11,    # number of sites (scaled, cap 50)
        "cdp": 0,           # CDP disclosure. Zero by default so adding the source
                            # does not silently shift existing scores. Set it
                            # deliberately and take the points from elsewhere, so
                            # the weights still total 100.
    })

    # How a CDP band is read.
    #   "disclosure"  any disclosure earns the full weight. The safe default.
    #   "gap"         weaker bands earn more, on the argument that a company
    #                 reporting badly has the greater unmet need. This is a
    #                 hypothesis worth testing, not an established fact.
    cdp_mode: str = "disclosure"

    # Priority tier thresholds on the 0-100 score.
    tier_a_min: float = 70
    tier_b_min: float = 45
    tier_c_min: float = 20  # below this (but fit) => NURTURE
