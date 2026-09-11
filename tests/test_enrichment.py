"""Tests for public-signal enrichment.

Run with pytest, or directly:  python3 tests/test_enrichment.py
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gtm_qualifier import Qualifier, ICPConfig, Verdict  # noqa: E402
from gtm_qualifier.enrichment import (Enricher, SBTiSignalSource, CBAMSignalSource,  # noqa: E402
                                      CDPSignalSource, ETSSectorInference, normalise,
                                      load_aliases, read_table, maturity_gap)


def _tmp(text, name="f.csv"):
    path = os.path.join(tempfile.mkdtemp(), name)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


SBTI_CSV = (
    "Company Name,Location,Near term - Target Status,Net zero committed\n"
    "AB Volvo,Sweden,Targets Set,Yes\n"
    "Siemens AG,Germany,Targets Set,Yes\n"
    "Brouwerij Voorbeeld N.V.,Netherlands,Targets Set,Yes\n"
    "Continental AG,Germany,Committed,\n"
)


def test_normalise_strips_legal_forms():
    assert normalise("AB Volvo") == "volvo"
    assert normalise("Volvo Group") == "volvo"
    assert normalise("BASF SE") == "basf"
    assert normalise("Saint-Gobain S.A.") == "saint gobain"
    # dotted legal forms must collapse, or legal-form variants never match
    assert normalise("Brouwerij Voorbeeld N.V.") == normalise("The BROUWERIJ VOORBEELD Company") == "brouwerij voorbeeld"


def test_exact_match_does_not_conflate_similar_names():
    """Siemens and Siemens Energy are different companies; never merge them."""
    src = SBTiSignalSource(_tmp(SBTI_CSV))
    assert src.signals_for({"name": "Siemens"}).get("sbti_committed") == "true"
    assert src.signals_for({"name": "Siemens Energy"}) == {}


def test_sbti_presence_sets_committed_and_netzero():
    src = SBTiSignalSource(_tmp(SBTI_CSV))
    sig = src.signals_for({"name": "Volvo Group"})
    assert sig["sbti_committed"] == "true"
    assert sig["has_net_zero_target"] == "true"


def test_sbti_leaves_netzero_unknown_when_blank():
    """A blank net-zero cell must stay unknown, not become a false 'no'."""
    src = SBTiSignalSource(_tmp(SBTI_CSV))
    sig = src.signals_for({"name": "Continental"})
    assert sig["sbti_committed"] == "true"
    assert "has_net_zero_target" not in sig


def test_unmatched_company_gets_nothing():
    src = SBTiSignalSource(_tmp(SBTI_CSV))
    assert src.signals_for({"name": "Totally Unknown Ltd"}) == {}


def test_aliases_fix_naming_differences():
    path = _tmp(SBTI_CSV)
    plain = SBTiSignalSource(path)
    assert plain.signals_for({"name": "Volvo Trucks"}) == {}
    aliased = SBTiSignalSource(path, aliases={"Volvo Trucks": "AB Volvo"})
    assert aliased.signals_for({"name": "Volvo Trucks"})["sbti_committed"] == "true"


def test_load_aliases_skips_header():
    path = _tmp("our name,dataset name\nBMW Group,Bayerische Motoren Werke AG\n")
    aliases = load_aliases(path)
    assert aliases == {"BMW Group": "Bayerische Motoren Werke AG"}


def test_cbam_derived_from_sector_only_for_covered_goods():
    src = CBAMSignalSource()
    assert src.signals_for({"sector": "Cement Manufacturing"})["cbam_exposed"] == "true"
    assert src.signals_for({"sector": "Steel Manufacturing"})["cbam_exposed"] == "true"
    # downstream users are deliberately left unknown, not flagged
    assert src.signals_for({"sector": "automotive"}) == {}
    assert src.signals_for({"sector": ""}) == {}


def test_ets_inference_requires_european_country():
    src = ETSSectorInference()
    assert src.signals_for({"sector": "cement", "country": "Germany"})["eu_ets_installation"] == "true"
    assert src.signals_for({"sector": "cement", "country": "United States"}) == {}
    assert src.signals_for({"sector": "software", "country": "Germany"}) == {}


def test_enricher_never_overwrites_existing_values():
    """Input data wins over enrichment; enrichment only fills blanks."""
    src = SBTiSignalSource(_tmp(SBTI_CSV))
    records = [{"name": "Volvo Group", "sbti_committed": "false"}]
    out, _ = Enricher([src]).enrich(records)
    assert out[0]["sbti_committed"] == "false"


def test_enricher_report_counts_and_lists_misses():
    src = SBTiSignalSource(_tmp(SBTI_CSV))
    records = [{"name": "Volvo Group"}, {"name": "Unknown Co"}]
    _, report = Enricher([src]).enrich(records)
    assert report.total == 2
    assert report.matched["sbti"] == 1
    assert "Unknown Co" in report.unmatched
    assert "sbti" in report.render()


def test_xlsx_reader_matches_csv_reader():
    try:
        from openpyxl import Workbook
    except ImportError:
        return  # openpyxl is a test-only convenience, not a runtime dependency
    from openpyxl import Workbook
    path = os.path.join(tempfile.mkdtemp(), "t.xlsx")
    wb = Workbook(); ws = wb.active
    ws.append(["Company Name", "Location"])
    ws.append(["AB Volvo", "Sweden"])
    ws.append(["Brouwerij Voorbeeld N.V.", "Netherlands"])
    wb.save(path)
    headers, rows = read_table(path)
    assert headers[:2] == ["Company Name", "Location"]
    assert len(rows) == 2
    assert rows[0]["Company Name"] == "AB Volvo"


def test_enrichment_lifts_score_end_to_end():
    """The whole point: a fitting company with no signals scores 0 and lands as
    NURTURE; after enrichment it scores and qualifies."""
    record = {
        "id": "1", "name": "Volvo Group", "domain": "volvogroup.com",
        "country": "Sweden", "sector": "Automotive Manufacturing",
        "employees": "100000", "contact_roles": "Head of Sustainability",
    }
    before = Qualifier(config=ICPConfig()).qualify([dict(record)])[0]
    assert before.verdict == Verdict.NURTURE
    assert before.priority_score == 0

    enriched, _ = Enricher([SBTiSignalSource(_tmp(SBTI_CSV))]).enrich([dict(record)])
    after = Qualifier(config=ICPConfig()).qualify(enriched)[0]
    assert after.verdict == Verdict.QUALIFIED
    assert after.priority_score > before.priority_score


CDP_CSV = (
    "company_name,climate change score\n"
    "AB Volvo,A-\n"
    "Nordstahl GmbH,C\n"
    "Aurora Chemicals Ltd,F\n"
    "Silent Co,\n"
)


def test_cdp_detects_name_and_score_columns():
    src = CDPSignalSource(_tmp(CDP_CSV))
    assert src.name_column == "company_name"
    assert "score" in (src.score_column or "")
    assert len(src) == 4


def test_cdp_disclosure_signal():
    src = CDPSignalSource(_tmp(CDP_CSV))
    sig = src.signals_for({"name": "Volvo Group"})     # normalises to AB Volvo
    assert sig["cdp_discloser"] == "true"
    assert sig["cdp_score"] == "A-"


def test_cdp_f_score_is_not_treated_as_disclosure():
    """F means asked but did not respond, so it is not evidence of a programme."""
    src = CDPSignalSource(_tmp(CDP_CSV))
    sig = src.signals_for({"name": "Aurora Chemicals Ltd"})
    assert "cdp_discloser" not in sig
    assert sig["cdp_requested_not_disclosed"] == "true"


def test_cdp_blank_score_still_records_disclosure():
    src = CDPSignalSource(_tmp(CDP_CSV))
    sig = src.signals_for({"name": "Silent Co"})
    assert sig["cdp_discloser"] == "true"
    assert "cdp_score" not in sig


def test_cdp_unmatched_returns_nothing():
    assert CDPSignalSource(_tmp(CDP_CSV)).signals_for({"name": "Nowhere Ltd"}) == {}


def test_cdp_weight_is_zero_by_default():
    """Adding the source must not silently move existing scores."""
    assert ICPConfig().signal_weights.get("cdp") == 0


def test_cdp_scores_when_weight_is_set():
    from gtm_qualifier import Company
    weights = dict(ICPConfig().signal_weights)
    weights["cdp"] = 10
    weights["footprint"] = 1      # keep the total at 100
    cfg = ICPConfig(signal_weights=weights)
    c = Company(id="1", name="X", domain="x.de", country="Germany",
                sector="Steel Manufacturing", employees=5000,
                cdp_discloser=True, cdp_score="C",
                contact_roles=["Head of Sustainability"])
    r = Qualifier(config=cfg).qualify([c])[0]
    assert "SIGNAL_CDP_DISCLOSER" in r.reason_codes
    assert r.priority_score >= 10


def test_cdp_gap_mode_favours_weaker_scores():
    """A company reporting badly may be the greater need. Opt-in behaviour."""
    from gtm_qualifier import Company
    weights = dict(ICPConfig().signal_weights)
    weights["cdp"] = 20
    weights["footprint"] = 0
    weights["sust_roles"] = 3
    def score(band):
        cfg = ICPConfig(signal_weights=weights, cdp_mode="gap")
        c = Company(id="1", name="X", domain="x.de", country="Germany",
                    sector="Steel Manufacturing", employees=5000,
                    cdp_discloser=True, cdp_score=band,
                    contact_roles=["Head of Sustainability"])
        return Qualifier(config=cfg).qualify([c])[0].priority_score
    assert score("C") > score("A")


def test_maturity_gap_gives_an_angle_for_each_band():
    for band in ("A", "B-", "C", "D", "F"):
        assert maturity_gap(band)
    assert maturity_gap(None) is None


def _run_all():
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    passed = 0
    for fn in fns:
        try:
            fn(); print(f"PASS  {fn.__name__}"); passed += 1
        except AssertionError as e:
            print(f"FAIL  {fn.__name__}: {e}")
        except Exception as e:  # noqa: BLE001
            print(f"ERROR {fn.__name__}: {type(e).__name__}: {e}")
    print(f"\n{passed}/{len(fns)} passed")
    return 0 if passed == len(fns) else 1


if __name__ == "__main__":
    raise SystemExit(_run_all())
