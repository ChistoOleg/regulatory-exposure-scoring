"""Apollo data source - auto-gathers companies (and contacts) by ICP.

This is the "lean pilot" gatherer from the build-vs-buy plan. It queries Apollo's
company search, optionally pulls a few contacts per company for the persona
filter, and maps everything onto our record schema. It is swappable for the
Cognism adapter with no change to the qualifier.

IMPORTANT
  * Uses a licensed data provider (consented B2B data) - NOT scraping.
  * Apollo API access generally requires a PAID plan; the free tier is web-export
    only (for which use ProviderCSVDataSource instead).
  * Endpoint paths and field names follow Apollo's documented schema at time of
    writing - verify against current Apollo docs, and adjust the mapping in
    ``_map_org`` if Apollo changes field names. The ``transport`` seam lets the
    mapping be unit-tested offline (see tests/test_datasources.py).
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse
from typing import Callable, Iterable, Optional

from .base import DataSource

_BASE = "https://api.apollo.io"
_MAX_RESPONSE_BYTES = 5_000_000
_MAX_RETRY_WAIT = 60.0

# Sensible ICP defaults; override via the constructor / CLI flags.
_DEFAULT_LOCATIONS = ["United Kingdom", "Germany", "France", "Spain", "Italy",
                      "Netherlands", "Belgium", "Sweden", "Poland", "Ireland"]
_DEFAULT_KEYWORDS = ["manufacturing", "industrial", "steel", "cement", "chemicals"]
# Titles we try to pull as contacts, to feed the persona filter.
_TARGET_TITLES = ["sustainability", "ESG", "facilities", "energy", "operations"]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _parse_json(raw: bytes) -> dict:
    text = (raw or b"").decode("utf-8", errors="replace") or "{}"
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {"message": text[:500]}


def _host(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    netloc = urlparse(url if "//" in url else "//" + url).netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    return netloc or None


Transport = Callable[[str, str, dict, Optional[bytes]], tuple]


class ApolloDataSource(DataSource):
    def __init__(
        self,
        api_key: str,
        *,
        locations: Optional[list] = None,
        keywords: Optional[list] = None,
        min_employees: int = 1000,
        per_page: int = 25,
        max_pages: int = 1,
        fetch_contacts: bool = True,
        transport: Optional[Transport] = None,
        max_retries: int = 3,
    ):
        self.api_key = api_key
        self.locations = locations or _DEFAULT_LOCATIONS
        self.keywords = keywords or _DEFAULT_KEYWORDS
        self.min_employees = min_employees
        self.per_page = per_page
        self.max_pages = max_pages
        self.fetch_contacts = fetch_contacts
        self._transport = transport or self._urllib_transport
        self.max_retries = max_retries

    def fetch(self) -> Iterable[dict]:
        for page in range(1, self.max_pages + 1):
            data = self._post("/v1/mixed_companies/search", {
                "page": page,
                "per_page": self.per_page,
                "organization_locations": self.locations,
                "q_organization_keyword_tags": self.keywords,
                "organization_num_employees_ranges": [f"{self.min_employees},1000000"],
            })
            orgs = data.get("organizations") or data.get("accounts") or []
            if not orgs:
                break
            for org in orgs:
                yield self._map_org(org)

    # ---- mapping ----
    def _map_org(self, org: dict) -> dict:
        domain = org.get("primary_domain") or _host(org.get("website_url"))
        return {
            "id": org.get("id") or domain or org.get("name"),
            "name": org.get("name"),
            "domain": domain,
            "country": org.get("country"),
            "sector": org.get("industry"),
            "employees": org.get("estimated_num_employees"),
            "revenue_eur": org.get("annual_revenue"),
            "num_sites": None,
            "contact_roles": self._contacts(org.get("id")) if self.fetch_contacts else [],
        }

    def _contacts(self, org_id) -> list:
        if not org_id:
            return []
        data = self._post("/v1/mixed_people/search", {
            "organization_ids": [org_id],
            "person_titles": _TARGET_TITLES,
            "per_page": 5,
        })
        people = data.get("people") or []
        return [p.get("title") for p in people if p.get("title")]

    # ---- HTTP ----
    def _post(self, path: str, payload: dict) -> dict:
        headers = {
            "Content-Type": "application/json",
            "Cache-Control": "no-cache",
            "X-Api-Key": self.api_key,
        }
        body = json.dumps(payload).encode("utf-8")
        for attempt in range(self.max_retries + 1):
            status, data = self._transport("POST", _BASE + path, headers, body)
            if 200 <= status < 300:
                return data or {}
            if status == 429 and attempt < self.max_retries:
                try:
                    wait = float((data or {}).get("retryAfter", 2 ** attempt))
                except (TypeError, ValueError):
                    wait = 2 ** attempt
                time.sleep(max(0.0, min(wait, _MAX_RETRY_WAIT)))
                continue
            raise RuntimeError(f"Apollo API error {status}: {data}")
        raise RuntimeError("Apollo API: rate limited, retries exhausted")

    @staticmethod
    def _urllib_transport(method: str, url: str, headers: dict, body: Optional[bytes]):
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with _OPENER.open(req, timeout=30) as resp:
                return resp.status, _parse_json(resp.read(_MAX_RESPONSE_BYTES))
        except urllib.error.HTTPError as e:
            return e.code, _parse_json(e.read(_MAX_RESPONSE_BYTES))
