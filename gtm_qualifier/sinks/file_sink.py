"""File sink - writes results to JSON or CSV. Works today."""
from __future__ import annotations
import csv as _csv
import json
from typing import Sequence
from .base import Sink
from ..models import QualificationResult

_COLUMNS = ["company_id", "name", "domain", "verdict", "tier", "priority_score",
            "confidence", "recommended_segment", "next_action", "reason_codes",
            "failed_filters", "evaluated_at"]

# Characters that make spreadsheet apps treat a cell as a formula (CWE-1236).
_FORMULA_TRIGGERS = ("=", "+", "-", "@", "\t", "\r", "\n")


def _safe_cell(value):
    """Neutralise CSV/spreadsheet formula injection by prefixing risky text.

    Only strings are touched; numbers pass through unchanged.
    """
    if isinstance(value, str) and value and value[0] in _FORMULA_TRIGGERS:
        return "'" + value
    return value


class FileSink(Sink):
    def __init__(self, path: str, fmt: str = "json"):
        self.path = path
        self.fmt = fmt.lower()

    def write(self, results: Sequence[QualificationResult]) -> None:
        if self.fmt == "json":
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump([r.to_dict() for r in results], f, indent=2, ensure_ascii=False)
        elif self.fmt == "csv":
            with open(self.path, "w", newline="", encoding="utf-8") as f:
                w = _csv.writer(f)
                w.writerow(_COLUMNS)
                for r in results:
                    d = r.to_dict()
                    row = [
                        d["company_id"], d["name"], d["domain"], d["verdict"], d["tier"],
                        d["priority_score"], d["confidence"], d["recommended_segment"],
                        d["next_action"], "|".join(d["reason_codes"]),
                        "|".join(d["failed_filters"]), d["evaluated_at"],
                    ]
                    w.writerow([_safe_cell(c) for c in row])
        else:
            raise ValueError(f"Unsupported format: {self.fmt!r} (use 'json' or 'csv')")
