"""Persistence, with the connection injected rather than opened here.

Why this module exists
----------------------
The module keeps one piece of durable state: the audit log of every
qualification decision, so we can answer months later why a company was skipped.
An append-only JSONL file is fine for a single CLI process and wrong inside the
HUB, where concurrent workers would interleave writes.

So it goes to the HUB's database. Per the integration spec this module never
opens a connection: the store takes one, and the HUB injects it.

Two backends behind one interface:

  SqlStore(conn)    the HUB path. Tables come from migrations/001_gtm.sql.
  FileStore(dir)    the standalone path, used by the CLI, tests and the demo,
                    where no database exists.

Callers use ``get_store(db=...)``: pass a connection and you get SQL, pass
nothing and you get files. Nothing else in the codebase needs to know which.

The SQL is written to the DB-API 2.0 standard with %s placeholders (psycopg2,
psycopg3, and other PostgreSQL drivers). If the HUB uses a different paramstyle,
the only thing to change is ``_P``.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

_P = "%s"   # DB-API paramstyle used in this module


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")




# ---------------------------------------------------------------- SQL backend
class SqlStore:
    """Reads and writes GTM state through a connection owned by the caller.

    The connection is never opened, closed or committed-on-destroy here. The HUB
    manages its lifecycle, including transactions, so a GTM operation can take
    part in a larger unit of work.
    """

    def __init__(self, conn):
        if conn is None:
            raise ValueError("SqlStore requires a connection. The HUB injects it.")
        self.conn = conn

    # ---- audit ----
    def append_audit(self, entry: dict) -> None:
        with self.conn.cursor() as cur:
            cur.execute(
                f"INSERT INTO gtm_audit (at, event, payload) VALUES ({_P},{_P},{_P})",
                [entry.get("at") or _now(), entry.get("event", "decision"),
                 json.dumps(entry, ensure_ascii=False)])



# --------------------------------------------------------------- file backend
class FileStore:
    """JSON Lines on disk. For the CLI, the demo and tests, never for the HUB."""

    def __init__(self, directory: str = "."):
        self.dir = directory
        self.audit_path = os.path.join(directory, "audit.log.jsonl")

    # ---- audit ----
    def append_audit(self, entry: dict) -> None:
        with open(self.audit_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def get_store(db=None, *, directory: str = "."):
    """Return the right store. Pass a connection for SQL, nothing for files."""
    return SqlStore(db) if db is not None else FileStore(directory)
