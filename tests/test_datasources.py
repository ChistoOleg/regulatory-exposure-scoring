"""Offline tests for the data-source adapters.

Apollo is tested with a fake transport (no key, no network); the importer is
tested against a temp CSV with provider-style headers.
Run with pytest, or:  python tests/test_datasources.py
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gtm_qualifier import Qualifier, ICPConfig, Verdict  # noqa: E402
from gtm_qualifier.datasources import ApolloDataSource, ProviderCSVDataSource  # noqa: E402


class FakeApollo:
    def __call__(self, method, url, headers, body):
        assert headers["X-Api-Key"] == "test-key"
        json.loads(body)  # body must be valid JSON
        if url.endswith("/mixed_companies/search"):
            return 200, {"organizations": [{
                "id": "org1", "name": "Nordstahl AG", "primary_domain": "nordstahl.de",
                "country": "Germany", "industry": "Steel Manufacturing",
                "estimated_num_employees": 8200, "annual_revenue": 2_100_000_000,
            }]}
        if url.endswith("/mixed_people/search"):
            return 200, {"people": [
                {"title": "Head of Sustainability"}, {"title": "Marketing Intern"}]}
        return 200, {}


def test_apollo_maps_org_to_schema():
    src = ApolloDataSource("test-key", transport=FakeApollo(), max_pages=1)
    records = list(src.fetch())
    assert len(records) == 1
    r = records[0]
    assert r["name"] == "Nordstahl AG"
    assert r["domain"] == "nordstahl.de"
    assert r["country"] == "Germany"
    assert r["sector"] == "Steel Manufacturing"
    assert r["employees"] == 8200
    assert "Head of Sustainability" in r["contact_roles"]


def test_apollo_records_qualify():
    src = ApolloDataSource("test-key", transport=FakeApollo(), max_pages=1)
    results = Qualifier(config=ICPConfig()).qualify(list(src.fetch()))
    # Apollo supplies firmographics but no sustainability signals, so a fitting
    # company passes the filters and lands as QUALIFIED or (more often) NURTURE,
    # to be enriched with intent signals later.
    assert results[0].verdict in (Verdict.QUALIFIED, Verdict.NURTURE)
    assert not results[0].failed_filters


def _write(tmp, text):
    path = os.path.join(tmp, "export.csv")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def test_provider_csv_maps_apollo_headers():
    tmp = tempfile.mkdtemp()
    path = _write(tmp,
        "Company,Website,# Employees,Industry,Company Country,Title\n"
        "Brigewell Foods,brigewell.co.uk,3400,Food & Beverage Manufacturing,United Kingdom,Sustainability Manager\n")
    rec = list(ProviderCSVDataSource(path, preset="apollo").fetch())[0]
    assert rec["name"] == "Brigewell Foods"
    assert rec["domain"] == "brigewell.co.uk"
    assert rec["employees"] == "3400"
    assert rec["sector"] == "Food & Beverage Manufacturing"
    assert rec["country"] == "United Kingdom"
    assert rec["contact_roles"] == "Sustainability Manager"


def test_provider_csv_sbti_preset_sets_constants():
    tmp = tempfile.mkdtemp()
    path = _write(tmp, "Company Name,Location,Sector\nIberica Cemento,Spain,Cement\n")
    rec = list(ProviderCSVDataSource(path, preset="sbti").fetch())[0]
    assert rec["name"] == "Iberica Cemento"
    assert rec["country"] == "Spain"
    assert rec["sbti_committed"] == "true"
    assert rec["has_net_zero_target"] == "true"


def test_provider_csv_custom_mapping():
    tmp = tempfile.mkdtemp()
    path = _write(tmp, "Acct,Web\nNordstahl,nordstahl.de\n")
    rec = list(ProviderCSVDataSource(path, mapping={"Acct": "name", "Web": "domain"}).fetch())[0]
    assert rec["name"] == "Nordstahl" and rec["domain"] == "nordstahl.de"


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
