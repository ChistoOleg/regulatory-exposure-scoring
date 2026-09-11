"""Offline tests for the HubSpot sink.

No network or credentials: a fake transport records every call and returns
canned responses, so we can assert the sink makes exactly the right requests.
Run with pytest, or directly:  python tests/test_hubspot_sink.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gtm_qualifier import Company, Qualifier, ICPConfig, Verdict  # noqa: E402
from gtm_qualifier.sinks import HubSpotSink  # noqa: E402


class FakeTransport:
    """Records (method, path, payload) and returns scripted responses.

    search_id: if set, the company-search call reports an existing company id
    (forcing UPDATE); if None, search returns no results (forcing CREATE).
    """
    def __init__(self, search_id=None):
        self.calls = []
        self.search_id = search_id

    def __call__(self, method, url, headers, body):
        import json
        path = url.split("hubapi.com", 1)[-1]
        payload = json.loads(body) if body else None
        self.calls.append((method, path, payload))
        assert headers["Authorization"].startswith("Bearer ")

        if path.endswith("/companies/search"):
            results = [{"id": self.search_id, "properties": {}}] if self.search_id else []
            return 200, {"results": results}
        if path.startswith("/crm/v3/properties/companies"):
            return 201, {"name": payload["name"]}
        return 201, {"id": self.search_id or "new-123"}

    def paths(self):
        return [p for _, p, _ in self.calls]


def _qualified():
    c = Company(id="1", name="Nordstahl", domain="nordstahl.de", country="Germany",
                sector="Steel Manufacturing", employees=8200, revenue_eur=2.1e9, num_sites=14,
                sbti_committed=True, has_net_zero_target=True, published_esg_report=True,
                eu_ets_installation=True, cbam_exposed=True, num_sustainability_roles=4,
                recent_sustainability_hire=True, contact_roles=["Head of Sustainability"])
    return Qualifier(config=ICPConfig()).qualify([c])[0]


def _dropped():
    """A DROP verdict. Built from suppression, since existing customers are now
    scored rather than excluded."""
    from gtm_qualifier import SuppressionList
    c = Company(id="2", name="Acme", domain="acme.de", country="Germany",
                sector="Steel Manufacturing", employees=8200,
                contact_roles=["Head of Sustainability"])
    return Qualifier(config=ICPConfig(),
                     suppression=SuppressionList(["acme.de"])).qualify([c])[0]


def test_ensure_properties_creates_all():
    t = FakeTransport()
    HubSpotSink("tok", transport=t).ensure_properties()
    prop_calls = [c for c in t.calls if c[1].startswith("/crm/v3/properties/companies")]
    assert len(prop_calls) == 7
    assert all(m == "POST" for m, _, _ in prop_calls)


def test_ensure_properties_ignores_conflict():
    def conflict(method, url, headers, body):
        return 409, {"message": "already exists"}
    HubSpotSink("tok", transport=conflict).ensure_properties()  # must not raise


def test_write_creates_when_absent():
    t = FakeTransport(search_id=None)
    summary = HubSpotSink("tok", transport=t).write([_qualified()])
    assert summary == {"created": 1, "updated": 0, "skipped": 0}
    assert "/crm/v3/objects/companies/search" in t.paths()
    method, path, payload = t.calls[-1]
    assert method == "POST" and path == "/crm/v3/objects/companies"
    props = payload["properties"]
    assert props["domain"] == "nordstahl.de"
    assert props["gtm_verdict"] == "QUALIFIED"
    assert props["gtm_priority_tier"] == "A"
    assert props["gtm_priority_score"] >= 70
    assert props["gtm_segment"] == "Heavy Industry / Metals"


def test_write_updates_when_present():
    t = FakeTransport(search_id="555")
    summary = HubSpotSink("tok", transport=t).write([_qualified()])
    assert summary == {"created": 0, "updated": 1, "skipped": 0}
    method, path, _ = t.calls[-1]
    assert method == "PATCH" and path == "/crm/v3/objects/companies/555"


def test_drop_is_skipped():
    t = FakeTransport()
    summary = HubSpotSink("tok", transport=t).write([_dropped()])
    assert summary == {"created": 0, "updated": 0, "skipped": 1}
    assert t.calls == []  # nothing sent to HubSpot for a DROP


def test_rate_limit_retry_then_succeed():
    state = {"n": 0}

    def flaky(method, url, headers, body):
        if url.endswith("/companies/search"):
            return 200, {"results": []}
        state["n"] += 1
        if state["n"] == 1:
            return 429, {"retryAfter": 0}   # first create attempt rate-limited
        return 201, {"id": "ok"}
    summary = HubSpotSink("tok", transport=flaky, max_retries=2).write([_qualified()])
    assert summary["created"] == 1
    assert state["n"] == 2  # retried once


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
