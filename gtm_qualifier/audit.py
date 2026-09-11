"""Append-only audit log (JSON Lines).

Every qualification decision is logged so the pipeline is auditable for GDPR /
compliance review. If no path is given it is a no-op (useful in tests).
"""
from __future__ import annotations
import json
from datetime import datetime, timezone


class AuditLog:
    """Append-only decision log. Writes to a JSONL file, or, when the HUB has
    injected a database connection, to the gtm_audit table through the store."""

    def __init__(self, path: str | None = None, store=None):
        self.path = path
        self.store = store

    def record(self, event: dict) -> None:
        event = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), **event}
        if self.store is not None:
            self.store.append_audit({"at": event["ts"],
                                     "event": event.get("event", "decision"),
                                     **event})
            return
        if not self.path:
            return
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")
