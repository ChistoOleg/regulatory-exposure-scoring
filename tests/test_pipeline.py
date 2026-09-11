"""Tests for the unified pipeline, the single entry point the AI HUB calls.

Run with pytest, or:  python3 tests/test_pipeline.py
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gtm_qualifier import run_pipeline, GTMPipeline, PipelineConfig  # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLE = os.path.join(HERE, "sample_data", "companies.csv")
SUPPRESS = os.path.join(HERE, "sample_data", "suppression.csv")


def _tmp(name):
    return os.path.join(tempfile.mkdtemp(), name)


def test_minimal_run_returns_plain_dict():
    out = run_pipeline({"source": "csv", "input_path": SAMPLE,
                        "audit_path": None, "out_path": None})
    assert isinstance(out, dict)
    assert out["ok"] is True
    assert out["summary"]["total"] == 15
    json.dumps(out)  # must survive a process boundary


def test_verdict_counts_match_the_qualifier():
    out = run_pipeline({"source": "csv", "input_path": SAMPLE,
                        "suppression_path": SUPPRESS, "audit_path": None,
                        "out_path": None})
    v = out["summary"]["verdicts"]
    # Existing clients and competitor customers are scored now, so they land in
    # QUALIFIED rather than DROP. DROP is left with suppression and duplicates.
    assert v["QUALIFIED"] == 5
    assert v["DROP"] == 2
    assert v["NEEDS_REVIEW"] == 1


def test_bad_config_returns_error_not_exception():
    out = run_pipeline({"not_a_real_setting": True})
    assert out["ok"] is False
    assert any("bad configuration" in e for e in out["errors"])


def test_missing_input_reports_cleanly():
    out = run_pipeline({"source": "csv", "input_path": "/no/such/file.csv",
                        "audit_path": None})
    assert out["ok"] is False
    assert any("load failed" in e for e in out["errors"])


def test_records_can_be_passed_directly():
    """The HUB may already hold the data and skip file loading entirely."""
    records = [{
        "id": "1", "name": "Nordstahl", "domain": "nordstahl.de", "country": "Germany",
        "sector": "Steel Manufacturing", "employees": "8200",
        "contact_roles": "Head of Sustainability", "sbti_committed": "true",
    }]
    out = run_pipeline({"source": "records", "audit_path": None, "out_path": None},
                       records=records)
    assert out["ok"] is True
    assert out["summary"]["total"] == 1
    assert out["results"][0]["verdict"] in ("QUALIFIED", "NURTURE")


def test_enrichment_stage_reports_matches():
    out = run_pipeline({"source": "csv", "input_path": SAMPLE, "cbam": True,
                        "audit_path": None, "out_path": None})
    assert out["enrichment"] is not None
    assert "cbam" in out["enrichment"]["matched"]
    assert "enrich" in [s["stage"] for s in out["stages"]]


def test_file_delivery_writes_output():
    path = _tmp("out.json")
    out = run_pipeline({"source": "csv", "input_path": SAMPLE, "out_path": path,
                        "audit_path": None})
    assert out["delivery"]["file"]["records"] == 15
    assert os.path.exists(path)


def test_hubspot_without_token_warns_and_continues():
    saved = os.environ.pop("HUBSPOT_TOKEN", None)
    try:
        out = run_pipeline({"source": "csv", "input_path": SAMPLE, "hubspot": True,
                            "audit_path": None, "out_path": None})
        assert out["ok"] is True                       # the run still completes
        assert any("HUBSPOT_TOKEN" in w for w in out["warnings"])
    finally:
        if saved:
            os.environ["HUBSPOT_TOKEN"] = saved


def test_pipeline_object_is_reusable():
    p = GTMPipeline(PipelineConfig(source="csv", input_path=SAMPLE,
                                   audit_path=None, out_path=None))
    a, b = p.run(), p.run()
    assert a.summary["total"] == b.summary["total"] == 15


def test_measured_ets_pressure_states_its_scope():
    """The replacement for the old inferred-ETS guess. It must say plainly that
    the number describes a sector and country, not the company."""
    index = os.path.join(HERE, "sample_data", "ets_sector_index.csv")
    out = run_pipeline({"source": "csv", "input_path": SAMPLE,
                        "ets_index_path": index,
                        "audit_path": None, "out_path": None})
    assert out["ok"] is True
    assert any("not per" in w and "company" in w for w in out["warnings"]), out["warnings"]
    assert out["enrichment"]["matched"]["ets_pressure"] > 0
    stage = next(s for s in out["stages"] if s.get("stage") == "ets_pressure")
    assert stage["coverage"]["pairs"] > 100


def test_existing_customers_are_scored_not_dropped():
    """Regression: a client must still appear in the output with a score, so the
    account team can see expansion potential rather than a blind spot."""
    records = [
        # in the ICP, so it reaches scoring and the relationship marker
        {"id": "1", "name": "Client Stahl GmbH", "domain": "clientstahl.de",
         "country": "Germany", "sector": "Steel Manufacturing", "employees": "9000",
         "contact_roles": "Head of Sustainability", "is_existing_customer": "true",
         "sbti_committed": "true"},
        # outside the configured sector list: still returned with a verdict
        # and a reason, never silently dropped
        {"id": "2", "name": "Example Retail Group", "domain": "exampleretail.se",
         "country": "Sweden", "sector": "Retail", "employees": "200000",
         "contact_roles": "Head of Sustainability", "is_existing_customer": "true"},
    ]
    out = run_pipeline({"source": "records", "audit_path": None, "out_path": None},
                       records)
    assert out["ok"] is True
    assert len(out["results"]) == 2

    client = next(r for r in out["results"] if r["company_id"] == "1")
    assert client["verdict"] != "DROP"
    assert client["priority_score"] > 0
    assert "RELATIONSHIP_EXISTING_CUSTOMER" in client["reason_codes"]

    retail = next(r for r in out["results"] if r["company_id"] == "2")
    assert retail["verdict"] != "DROP"
    assert retail["reason_codes"], "a rejected company must still say why"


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
