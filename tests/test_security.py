"""Regression tests for the security hardening.

Run with pytest, or directly:  python tests/test_security.py
"""
import csv
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gtm_qualifier import Company, Qualifier, ICPConfig  # noqa: E402
from gtm_qualifier.models import _to_int, _to_float        # noqa: E402
from gtm_qualifier.sinks import FileSink                    # noqa: E402
from gtm_qualifier.sinks.file_sink import _safe_cell        # noqa: E402


def test_safe_cell_neutralises_formulas():
    for payload in ("=1+1", "+1", "-1", "@SUM(A1)", "\t=x", "=HYPERLINK(\"http://evil\")"):
        out = _safe_cell(payload)
        assert out.startswith("'"), f"{payload!r} not neutralised"
    # ordinary values are untouched
    assert _safe_cell("Nordstahl GmbH") == "Nordstahl GmbH"
    assert _safe_cell(92.0) == 92.0


def test_csv_output_has_no_live_formula():
    malicious = Company(id="1", name='=cmd|"/c calc"!A1', domain="evil.de",
                        country="Germany", sector="Steel Manufacturing",
                        employees=5000, contact_roles=["Head of Sustainability"])
    results = Qualifier(config=ICPConfig()).qualify([malicious])
    path = os.path.join(tempfile.mkdtemp(), "out.csv")
    FileSink(path, "csv").write(results)
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    name_idx = rows[0].index("name")
    name_cell = rows[1][name_idx]
    assert not name_cell.startswith("="), "formula reached the CSV unescaped"
    assert name_cell.startswith("'")


def test_numeric_parsing_rejects_non_finite():
    for bad in ("1e400", "inf", "-inf", "nan", "Infinity", "NaN"):
        assert _to_int(bad) is None, f"_to_int({bad!r}) should be None"
        assert _to_float(bad) is None, f"_to_float({bad!r}) should be None"


def test_overflow_does_not_crash_pipeline():
    c = Company.from_record({
        "id": "1", "name": "Overflow Co", "domain": "of.de", "country": "Germany",
        "sector": "Steel Manufacturing", "employees": "1e400", "revenue_eur": "inf",
        "contact_roles": "Head of Sustainability",
    })
    assert c.employees is None and c.revenue_eur is None
    # must still qualify cleanly without raising
    res = Qualifier(config=ICPConfig()).qualify([c])[0]
    assert res is not None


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
