"""Cognism data source - STUB.

This is the seam where GDPR-compliant EMEA data plugs in once credentials exist.
Implement fetch() against the Cognism Search API and map each result onto our
record schema (see Company.from_record):

    company_record = {
        "id": result["id"],
        "name": result["name"],
        "domain": result["domain"],
        "country": result["location"]["country"],
        "sector": result["industry"],
        "employees": result["employeeCount"],
        "revenue_eur": result["revenue"],          # convert currency if needed
        "num_sites": ...,                           # may need a separate source
        "contact_roles": [c["jobTitle"] for c in result["contacts"]],
        # sustainability signals (sbti/net_zero/ets/cbam) usually come from the
        # free public sources, not Cognism - merge them in before qualifying.
    }

No scraping. Cognism supplies consented, DNC-screened B2B data.
"""
from __future__ import annotations
from typing import Iterable
from .base import DataSource


class CognismDataSource(DataSource):
    def __init__(self, api_key: str, search: dict):
        self.api_key = api_key
        self.search = search

    def fetch(self) -> Iterable[dict]:
        raise NotImplementedError(
            "Cognism adapter not wired yet. Set COGNISM_API_KEY and implement "
            "fetch() against the Cognism Search API (see this file's docstring)."
        )
