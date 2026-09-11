"""Tests for the EEA EU ETS sector pressure signal.

The important property under test is honesty about scope: this signal describes
a sector in a country, never an individual company, and everything it returns
must carry the arithmetic that produced it.

Run with pytest, or:  python3 tests/test_ets.py
"""
import csv
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gtm_qualifier.enrichment.ets_sector import (  # noqa: E402
    ETSSectorPressureSource, group_for_sector, country_code_for)

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX = os.path.join(HERE, "sample_data", "ets_sector_index.csv")


def _source():
    return ETSSectorPressureSource(INDEX)


# ---------------- mapping ----------------
def test_sector_keywords_map_to_ets_groups():
    assert group_for_sector("Steel Manufacturing") == "metals"
    assert group_for_sector("Cement and Building Materials") == "minerals"
    assert group_for_sector("Speciality Chemicals") == "chemicals"
    assert group_for_sector("Pulp and Paper") == "paper"
    assert group_for_sector("Oil and Gas Refining") == "energy"


def test_sectors_outside_the_ets_get_no_group():
    """Most retail, telecoms and banking companies run no ETS installation.
    Returning None is the honest answer, not a zero."""
    for sector in ("Retail Banking", "Telecommunications", "Software", None, ""):
        assert group_for_sector(sector) is None


def test_country_names_and_codes_both_work():
    assert country_code_for("Germany") == "DE"
    assert country_code_for("the Netherlands") == "NL"
    assert country_code_for("DE") == "DE"
    assert country_code_for("Atlantis") == ""


# ---------------- lookups ----------------
def test_index_loads_the_real_eea_data():
    cov = _source().coverage()
    assert cov["pairs"] > 100
    assert cov["countries"] >= 25
    assert cov["reference_year"] >= 2024


def test_lookup_returns_the_full_derivation():
    found = _source().lookup("Germany", "Power Generation")
    assert found is not None
    assert 0.0 <= found["deficit_ratio"] <= 1.0
    assert "deficit ratio =" in found["derivation"]
    assert found["scope"].startswith("sector and country")


def test_arithmetic_in_the_record_is_self_consistent():
    src = _source()
    for country in ("Germany", "France", "Spain"):
        for sector in ("Steel Manufacturing", "Power Generation", "Cement"):
            f = src.lookup(country, sector)
            if not f:
                continue
            expected = (f["verified_emissions_t"] - f["free_allocation_units"]) / f["verified_emissions_t"]
            assert abs(max(0.0, min(1.0, expected)) - f["deficit_ratio"]) < 0.001


def test_power_carries_more_pressure_than_steel():
    """Free allocation shields carbon leakage sectors while the power sector has
    been fully auctioned since 2013, so the data must reflect that ordering."""
    src = _source()
    power = src.lookup("Germany", "Power Generation")
    steel = src.lookup("Germany", "Steel Manufacturing")
    assert power and steel
    assert power["deficit_ratio"] > steel["deficit_ratio"]


def test_unknown_country_or_sector_returns_none():
    src = _source()
    assert src.lookup("Japan", "Steel Manufacturing") is None
    assert src.lookup("Germany", "Retail Banking") is None
    assert src.lookup(None, None) is None


def test_missing_index_explains_how_to_build_it():
    try:
        ETSSectorPressureSource("/no/such/index.csv")
    except FileNotFoundError as e:
        assert "build_ets_index.py" in str(e)
        return
    raise AssertionError("a missing index must say how to rebuild it")


def test_malformed_rows_are_skipped_not_fatal():
    path = os.path.join(tempfile.mkdtemp(), "idx.csv")
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["country_code", "sector_group", "year", "verified_emissions_t",
                    "free_allocation_units", "deficit_units", "deficit_ratio",
                    "verified_3y_change_pct"])
        w.writerow(["DE", "metals", "2025", "not-a-number", "1", "1", "0.5", ""])
        w.writerow(["DE", "energy", "2025", "100", "10", "90", "0.9", "-3.1"])
    src = ETSSectorPressureSource(path)
    assert src.coverage()["pairs"] == 1
    assert src.lookup("Germany", "Power Generation")["deficit_ratio"] == 0.9


# ---------------- scoring integration ----------------
def test_signal_reaches_the_score_with_its_basis():
    """Uses a sector inside the ICP, since a disqualified company is never
    scored and would carry no breakdown at all."""
    from gtm_qualifier import Company, Qualifier, ICPConfig
    src = _source()
    pressure = src.lookup("Belgium", "Chemicals")
    assert pressure and pressure["deficit_ratio"] > 0
    c = Company(id="1", name="Test Chemie NV", domain="test.be", country="Belgium",
                sector="Chemicals", employees=4000,
                contact_roles=["Head of Sustainability"],
                ets_sector_pressure=pressure)
    r = Qualifier(config=ICPConfig()).qualify([c])[0]
    contribution = next(x for x in r.score_breakdown["contributions"]
                        if x["signal"] == "ets_pressure")
    assert contribution["present"] is True
    assert contribution["points_awarded"] > 0
    assert "deficit ratio =" in contribution["detail"]


def test_a_shielded_sector_scores_nothing_and_says_why():
    from gtm_qualifier import Company, Qualifier, ICPConfig
    c = Company(id="1", name="Test Stahl", domain="t.de", country="Germany",
                sector="Steel Manufacturing", employees=4000,
                contact_roles=["Head of Sustainability"],
                ets_sector_pressure=_source().lookup("Germany", "Steel Manufacturing"))
    r = Qualifier(config=ICPConfig()).qualify([c])[0]
    contribution = next(x for x in r.score_breakdown["contributions"]
                        if x["signal"] == "ets_pressure")
    assert contribution["points_awarded"] == 0
    assert contribution["detail"]


def test_weights_still_total_one_hundred():
    """Adding a signal must not let the score exceed its own ceiling."""
    from gtm_qualifier import ICPConfig
    assert sum(ICPConfig().signal_weights.values()) == 100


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
