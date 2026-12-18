"""Tests for the HUB integration surface.

Two things are being proved here:

  1. Every public function is callable with no server and no database running,
     takes plain arguments and returns plain JSON-serializable data.
  2. When a connection IS supplied, the module uses it and never opens its own.
     A fake connection records the SQL it was asked to run, so the injection is
     verified rather than assumed.

Run with pytest, or:  python3 tests/test_api.py
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gtm_qualifier import api  # noqa: E402
from gtm_qualifier.storage import SqlStore, FileStore, get_store  # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLE = os.path.join(HERE, "sample_data", "companies.csv")


def _tmpdir():
    return tempfile.mkdtemp()


# ---------------- a fake DB-API connection ----------------
class FakeCursor:
    def __init__(self, conn):
        self.conn = conn
        self.description = None
        self._rows = []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, args=None):
        self.conn.statements.append((" ".join(sql.split()), list(args or [])))
        self._rows = self.conn.next_rows
        self.description = self.conn.next_description

    def fetchall(self):
        return self._rows

    def fetchone(self):
        return self._rows[0] if self._rows else None


class FakeConn:
    """Records SQL. Never talks to a database, which is the point."""
    def __init__(self):
        self.statements = []
        self.next_rows = []
        self.next_description = None

    def cursor(self):
        return FakeCursor(self)


# ---------------- shape of the surface ----------------
def test_manifest_is_plain_json():
    m = api.manifest()
    json.dumps(m)
    assert m["name"] == "gtm-lead-qualifier"
    assert any("contact anyone" in c for c in m["cannot"])
    assert m["tables"] == ["gtm_audit"]


def test_manifest_lists_every_env_var_it_reads():
    names = {v["name"] for v in api.REQUIRED_ENV_VARS}
    assert "GTM_HUBSPOT_TOKEN" in names
    assert "GTM_APOLLO_API_KEY" in names
    for entry in api.REQUIRED_ENV_VARS:
        assert entry["used_for"] and entry["required_for"]


def test_settings_schema_is_typed():
    schema = api.settings_schema()["settings"]
    assert schema["cbam"] == "boolean"
    assert schema["input_path"] == "string"


def test_qualify_runs_with_no_server_and_no_db():
    """The acceptance test from the spec: import, call, get plain data back."""
    out = api.qualify(input_path=SAMPLE, cbam=True)
    assert out["ok"] is True
    assert out["summary"]["total"] == 15
    json.dumps(out)                       # must survive a router serialising it
    assert out["store"] == "files"


def test_every_result_carries_its_derivation():
    """Spec item 10: no estimated figure without a visible basis."""
    out = api.qualify(input_path=SAMPLE, cbam=True)
    scored = [r for r in out["results"] if r["priority_score"] > 0]
    assert scored, "expected at least one scored company"
    for row in scored:
        b = row["score_breakdown"]
        assert b["formula"]
        assert b["assumptions"]
        assert b["contributions"]
        awarded = sum(c["points_awarded"] for c in b["contributions"])
        assert abs(awarded - b["total"]) < 0.15   # the parts explain the whole


def test_breakdown_names_the_unreachable_ceiling():
    out = api.qualify(input_path=SAMPLE)
    b = next(r["score_breakdown"] for r in out["results"] if r["priority_score"] > 0)
    assert b["max_possible"] == 100.0
    assert b["max_reachable_today"] < b["max_possible"]
    # The README quotes this ceiling; company-level eu_ets has no source today.
    assert b["max_reachable_today"] == 54.0


def test_qualify_records_reads_no_files():
    out = api.qualify_records([{
        "id": "1", "name": "Nordstahl", "domain": "nordstahl.de", "country": "Germany",
        "sector": "Steel Manufacturing", "employees": "8200",
        "contact_roles": "Head of Sustainability", "sbti_committed": "true",
    }])
    assert out["ok"] is True
    assert out["summary"]["total"] == 1


def test_qualify_records_rejects_a_non_list():
    assert api.qualify_records("not a list")["ok"] is False


def test_missing_file_is_a_failure_not_an_exception():
    out = api.qualify(input_path="/no/such/file.csv")
    assert out["ok"] is False
    assert out["errors"]


# ---------------- drafts ----------------
def test_store_selection_follows_the_db_argument():
    assert isinstance(get_store(None), FileStore)
    assert isinstance(get_store(FakeConn()), SqlStore)


def test_sql_store_refuses_to_invent_a_connection():
    try:
        SqlStore(None)
    except ValueError as e:
        assert "injects" in str(e)
        return
    raise AssertionError("SqlStore must not accept a missing connection")


def test_module_never_opens_a_connection_itself():
    """Grep level check: no driver imports, no connect() calls in the package."""
    import pathlib
    root = pathlib.Path(HERE) / "gtm_qualifier"
    # Real usage, not prose: the storage docstring names drivers on purpose.
    banned = ("import psycopg2", "import psycopg", "psycopg2.connect(",
              "psycopg.connect(", "import sqlalchemy", "create_engine(",
              "sqlite3.connect(", "import pymysql")
    for path in root.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for token in banned:
            assert token not in text, f"{path.name} references {token}"


def test_module_ships_no_web_server():
    import pathlib
    root = pathlib.Path(HERE) / "gtm_qualifier"
    banned = ("FastAPI(", "Flask(", "uvicorn", "APIRouter", "@app.route",
              "BaseHTTPRequestHandler")
    for path in root.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for token in banned:
            assert token not in text, f"{path.name} contains {token}"


def test_no_outreach_function_is_exported():
    """The module qualifies and scores. It cannot contact anyone."""
    for name in api.__all__:
        low = name.lower()
        for banned in ("send", "draft", "outreach", "optout", "contact", "email"):
            assert banned not in low, f"{name} looks like an outreach function"


def test_audit_writes_through_the_injected_connection():
    conn = FakeConn()
    from gtm_qualifier.storage import SqlStore
    SqlStore(conn).append_audit({"event": "decision", "company_id": "1"})
    sql, args = conn.statements[0]
    assert "INSERT INTO gtm_audit" in sql


class RoutingFakeConn:
    """A fake that can answer the reads the drafting stage performs, so a full
    qualify(outreach=True, db=conn) run completes against it."""
    def __init__(self):
        self.statements = []

    def cursor(self):
        conn = self

        class Cur:
            description = None

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def execute(self, sql, args=None):
                flat = " ".join(sql.split())
                conn.statements.append((flat, list(args or [])))
                if "FROM gtm_optout" in flat:
                    self.description = [("kind",), ("value",), ("action",), ("at",), ("source",)]
                    self._rows = []
                elif "GROUP BY status" in flat:
                    self.description = [("status",), ("count",)]
                    self._rows = []
                else:
                    self.description = None
                    self._rows = []

            def fetchall(self):
                return self._rows

            def fetchone(self):
                return self._rows[0] if self._rows else None
        return Cur()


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
