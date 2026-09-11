"""Do-not-contact / suppression list (a GDPR + deliverability necessity).

Matching is on the normalised domain key so 'www.Acme.com/' and 'acme.com'
collapse to the same entry.
"""
from __future__ import annotations
import csv


class SuppressionList:
    def __init__(self, domains=None):
        self._domains = set()
        for d in (domains or []):
            self.add(d)

    @staticmethod
    def _norm(domain: str) -> str:
        d = (domain or "").strip().lower()
        for p in ("http://", "https://"):
            if d.startswith(p):
                d = d[len(p):]
        if d.startswith("www."):
            d = d[4:]
        return d.rstrip("/")

    def add(self, domain: str) -> None:
        d = self._norm(domain)
        if d:
            self._domains.add(d)

    def contains(self, domain_key: str) -> bool:
        return self._norm(domain_key) in self._domains

    def __len__(self) -> int:
        return len(self._domains)

    @classmethod
    def from_csv(cls, path: str, column: str = "domain") -> "SuppressionList":
        sl = cls()
        with open(path, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                sl.add(row.get(column, ""))
        return sl
