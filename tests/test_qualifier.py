"""Tests for the qualifier. Run with pytest, or directly:  python tests/test_qualifier.py

Companies are built inline so the assertions are deterministic and independent
of the sample CSV.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gtm_qualifier import Company, Qualifier, ICPConfig, SuppressionList, Verdict, Tier  # noqa: E402


def q(company, suppression=None):
    return Qualifier(config=ICPConfig(), suppression=suppression).qualify([company])[0]


def base(**kw):
    """A clearly-qualified German steelmaker; override fields per test."""
    d = dict(
        id="x", name="Test Co", domain="test.example",
        country="Germany", sector="Steel Manufacturing",
        employees=5000, revenue_eur=1_000_000_000, num_sites=10,
        contact_roles=["Head of Sustainability"],
    )
    d.update(kw)
    return Company(**d)


def test_clear_qualify_tier_a():
    r = q(base(sbti_committed=True, has_net_zero_target=True, published_esg_report=True,
               eu_ets_installation=True, cbam_exposed=True, num_sustainability_roles=4,
               recent_sustainability_hire=True))
    assert r.verdict == Verdict.QUALIFIED
    assert r.tier == Tier.A
    assert r.priority_score >= 70
    assert r.recommended_segment == "Heavy Industry / Metals"


def test_too_small_disqualified():
    r = q(base(employees=200, revenue_eur=40_000_000))
    assert r.verdict == Verdict.DISQUALIFIED
    assert "size" in r.failed_filters


def test_non_europe_disqualified():
    r = q(base(country="United States"))
    assert r.verdict == Verdict.DISQUALIFIED
    assert "geography" in r.failed_filters


def test_wrong_sector_disqualified():
    r = q(base(sector="Banking & Financial Services"))
    assert r.verdict == Verdict.DISQUALIFIED
    assert "sector" in r.failed_filters


def test_no_persona_disqualified():
    r = q(base(contact_roles=["Marketing Manager", "Sales Director"]))
    assert r.verdict == Verdict.DISQUALIFIED
    assert "persona" in r.failed_filters


def test_existing_customer_is_scored_not_dropped():
    """Clients are scored so the installed base and its expansion room stay visible."""
    r = q(base(is_existing_customer=True))
    assert r.verdict != Verdict.DROP
    assert r.priority_score > 0
    assert "RELATIONSHIP_EXISTING_CUSTOMER" in r.reason_codes


def test_existing_customer_routed_away_from_cold_outreach():
    r = q(base(is_existing_customer=True))
    assert "account management" in r.next_action
    assert "no cold outreach" in r.next_action


def test_existing_customer_can_still_be_excluded_by_config():
    cfg = ICPConfig(exclude_existing_customers=True)
    r = Qualifier(config=cfg).qualify([base(is_existing_customer=True)])[0]
    assert r.verdict == Verdict.DROP
    assert "EXCLUDED_EXISTING_CUSTOMER" in r.reason_codes


def test_competitor_customer_is_scored_as_a_switch_play():
    r = q(base(is_competitor_customer=True))
    assert r.verdict != Verdict.DROP
    assert "RELATIONSHIP_COMPETITOR_CUSTOMER" in r.reason_codes
    assert "witch" in r.next_action


def test_suppression_is_not_switched_off_by_the_relationship_change():
    """Do-not-contact is a compliance control, so it must still exclude."""
    r = q(base(), suppression=SuppressionList(["test.example"]))
    assert r.verdict == Verdict.DROP
    assert "EXCLUDED_SUPPRESSED" in r.reason_codes


def test_suppression_drop():
    sup = SuppressionList(["test.example"])
    r = q(base(), suppression=sup)
    assert r.verdict == Verdict.DROP
    assert "EXCLUDED_SUPPRESSED" in r.reason_codes


def test_missing_data_needs_review():
    r = q(base(country=None, sector=None, employees=None, revenue_eur=None))
    assert r.verdict == Verdict.NEEDS_REVIEW
    assert r.confidence < 0.5


def test_nurture_when_no_signals():
    r = q(base(num_sites=1))  # fits, but essentially no intent signals
    assert r.verdict == Verdict.NURTURE
    assert r.priority_score < 20


def test_duplicate_dropped():
    results = Qualifier(config=ICPConfig()).qualify([base(), base()])
    assert results[0].verdict != Verdict.DROP
    assert results[1].verdict == Verdict.DROP
    assert "EXCLUDED_DUPLICATE" in results[1].reason_codes


def test_persona_unknown_still_qualifies():
    r = q(base(contact_roles=[], eu_ets_installation=True, cbam_exposed=True))
    assert r.verdict in (Verdict.QUALIFIED, Verdict.NURTURE)
    assert "FIT_PERSONA_UNKNOWN" in r.reason_codes


def test_ranking_order():
    strong = q(base(sbti_committed=True, eu_ets_installation=True, cbam_exposed=True))
    weak = q(base(num_sites=2))
    assert strong.priority_score > weak.priority_score


def _run_all():
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    passed = 0
    for fn in fns:
        try:
            fn()
            print(f"PASS  {fn.__name__}")
            passed += 1
        except AssertionError as e:
            print(f"FAIL  {fn.__name__}: {e}")
        except Exception as e:  # noqa: BLE001
            print(f"ERROR {fn.__name__}: {type(e).__name__}: {e}")
    print(f"\n{passed}/{len(fns)} passed")
    return 0 if passed == len(fns) else 1


if __name__ == "__main__":
    raise SystemExit(_run_all())
