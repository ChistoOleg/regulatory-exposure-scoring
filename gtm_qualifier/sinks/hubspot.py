"""HubSpot sink - writes qualification results back to the HubSpot CRM.

This is the results-out seam of the module. It:
  1. (optionally) ensures the gtm_* custom company properties exist
  2. upserts each actionable company by domain (search -> create/update)
  3. sets the qualification properties so sales can sort/filter in HubSpot

Design choices:
  * Standard library only (urllib) - keeps the module dependency-free.
  * A ``transport`` seam lets tests inject a fake HTTP client, so the logic is
    verified offline without real API calls or credentials.
  * DROP / DISQUALIFIED rows are NOT written by default - they belong in the
    suppression/audit trail, not the CRM. Configure via ``write_verdicts``.

Usage:
    sink = HubSpotSink(access_token=os.environ["HUBSPOT_TOKEN"])
    sink.ensure_properties()      # one-time per portal (idempotent)
    summary = sink.write(results)
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from urllib.parse import quote
from typing import Callable, Optional, Sequence

from .base import Sink
from ..models import QualificationResult, Verdict

_MAX_RESPONSE_BYTES = 5_000_000   # cap response read to avoid memory exhaustion
_MAX_RETRY_WAIT = 60.0            # cap rate-limit backoff so we can't be stalled


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse to follow redirects, so the bearer token is never replayed to
    another host. A 3xx becomes an HTTPError that the transport reports normally."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _parse_json(raw: bytes) -> dict:
    text = (raw or b"").decode("utf-8", errors="replace") or "{}"
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {"message": text[:500]}

# (name, label, type, fieldType) for the custom company properties we set.
_PROPERTY_DEFS = [
    ("gtm_verdict", "GTM Verdict", "string", "text"),
    ("gtm_priority_tier", "GTM Priority Tier", "string", "text"),
    ("gtm_priority_score", "GTM Priority Score", "number", "number"),
    ("gtm_segment", "GTM Segment", "string", "text"),
    ("gtm_next_action", "GTM Next Action", "string", "text"),
    ("gtm_reason_codes", "GTM Reason Codes", "string", "text"),
    ("gtm_qualified_at", "GTM Qualified At", "string", "text"),
]

# Verdicts worth putting in front of sales by default.
_DEFAULT_WRITE = frozenset({Verdict.QUALIFIED, Verdict.NURTURE, Verdict.NEEDS_REVIEW})


class HubSpotError(RuntimeError):
    def __init__(self, status: int, body):
        super().__init__(f"HubSpot API error {status}: {body}")
        self.status = status
        self.body = body


# transport(method, url, headers, body_bytes) -> (status_int, parsed_json_dict)
Transport = Callable[[str, str, dict, Optional[bytes]], tuple]


class HubSpotSink(Sink):
    def __init__(
        self,
        access_token: str,
        *,
        base_url: str = "https://api.hubapi.com",
        write_verdicts: frozenset = _DEFAULT_WRITE,
        property_group: str = "companyinformation",
        transport: Optional[Transport] = None,
        max_retries: int = 3,
    ):
        self.access_token = access_token
        self.base_url = base_url.rstrip("/")
        self.write_verdicts = frozenset(write_verdicts)
        self.property_group = property_group
        self._transport = transport or self._urllib_transport
        self.max_retries = max_retries

    # ---------------- public API ----------------
    def ensure_properties(self) -> None:
        """Create the gtm_* company properties if they don't already exist.

        Idempotent: a 409 (already exists) is treated as success.
        """
        for name, label, ptype, field_type in _PROPERTY_DEFS:
            payload = {
                "name": name, "label": label, "type": ptype,
                "fieldType": field_type, "groupName": self.property_group,
            }
            try:
                self._request("POST", "/crm/v3/properties/companies", payload)
            except HubSpotError as e:
                if e.status != 409:  # 409 = property already exists
                    raise

    def write(self, results: Sequence[QualificationResult]) -> dict:
        """Upsert actionable results into HubSpot. Returns a summary dict."""
        summary = {"created": 0, "updated": 0, "skipped": 0}
        for r in results:
            if r.verdict not in self.write_verdicts or not r.domain:
                summary["skipped"] += 1
                continue
            props = self._props_for(r)
            company_id = self._find_company_id(r.domain)
            if company_id:
                self._request("PATCH",
                              f"/crm/v3/objects/companies/{quote(str(company_id), safe='')}",
                              {"properties": props})
                summary["updated"] += 1
            else:
                props.setdefault("domain", r.domain)
                props.setdefault("name", r.name)
                self._request("POST", "/crm/v3/objects/companies",
                              {"properties": props})
                summary["created"] += 1
        return summary

    # ---------------- internals ----------------
    def _props_for(self, r: QualificationResult) -> dict:
        return {
            "gtm_verdict": r.verdict.value,
            "gtm_priority_tier": r.tier.value,
            "gtm_priority_score": r.priority_score,
            "gtm_segment": r.recommended_segment or "",
            "gtm_next_action": r.next_action,
            "gtm_reason_codes": ";".join(r.reason_codes),
            "gtm_qualified_at": r.evaluated_at,
        }

    def _find_company_id(self, domain: str) -> Optional[str]:
        payload = {
            "filterGroups": [{"filters": [
                {"propertyName": "domain", "operator": "EQ", "value": domain}
            ]}],
            "properties": ["domain"],
            "limit": 1,
        }
        data = self._request("POST", "/crm/v3/objects/companies/search", payload)
        results = data.get("results") or []
        return results[0]["id"] if results else None

    def _request(self, method: str, path: str, payload: Optional[dict] = None) -> dict:
        url = self.base_url + path
        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
        }
        body = json.dumps(payload).encode("utf-8") if payload is not None else None

        for attempt in range(self.max_retries + 1):
            status, data = self._transport(method, url, headers, body)
            if 200 <= status < 300:
                return data or {}
            if status == 429 and attempt < self.max_retries:
                # respect Retry-After if present, else exponential backoff (capped)
                try:
                    wait = float((data or {}).get("retryAfter", 2 ** attempt))
                except (TypeError, ValueError):
                    wait = 2 ** attempt
                time.sleep(max(0.0, min(wait, _MAX_RETRY_WAIT)))
                continue
            raise HubSpotError(status, data)
        raise HubSpotError(429, {"message": "rate limited, retries exhausted"})

    @staticmethod
    def _urllib_transport(method: str, url: str, headers: dict, body: Optional[bytes]):
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with _OPENER.open(req, timeout=30) as resp:
                return resp.status, _parse_json(resp.read(_MAX_RESPONSE_BYTES))
        except urllib.error.HTTPError as e:
            return e.code, _parse_json(e.read(_MAX_RESPONSE_BYTES))
