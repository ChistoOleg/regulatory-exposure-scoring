"""The GTM module's public surface for the HUB.

Every capability is a plain function: typed arguments in, JSON-serializable
plain data out. No web server, no routes, no database connection opened here.
The HUB imports these and generates its own router.

    from gtm_qualifier.api import qualify, list_drafts, approve_draft

    result = qualify(input_path="uploads/apollo.csv", preset="apollo", cbam=True)
    drafts = list_drafts(db=conn)
    approve_draft("c1|Example Industrial AB", approved_by="analyst@example.com", db=conn)

Conventions used throughout, so the HUB can rely on them:

  * Return values are always dicts built from primitives, lists and dicts.
    Nothing returns a dataclass, an enum or a DataFrame.
  * Every function returns ``{"ok": bool, ...}``. Expected failures (a missing
    file, an unknown draft key, an illegal status change) come back as
    ``ok: false`` with an ``error`` string, not as an exception, so a router can
    map them to a status code without a try block around every call.
  * Unexpected failures still raise, because those are bugs and should surface.
  * Any function touching stored state takes ``db``. Pass the HUB's connection
    and it uses the database; omit it and it falls back to local files, which is
    what the CLI, the demo and the tests do.
  * Nothing here sends email. There is no send function, by design.
"""
from __future__ import annotations

import os
from typing import Any, Optional

from .models import normalise_domain
from .pipeline import run_pipeline as _run_pipeline
from .storage import get_store

__all__ = [
    "manifest", "settings_schema", "qualify", "qualify_records",
    "REQUIRED_ENV_VARS",
]

# Exact environment variables this module reads. Nothing else, and no literals
# anywhere in the code. Each is optional: a missing one disables that capability
# with a warning rather than failing the run.
REQUIRED_ENV_VARS = [
    {"name": "GTM_HUBSPOT_TOKEN", "used_for": "writing verdicts and scores to the CRM",
     "required_for": "deliver to HubSpot", "fallback": "HUBSPOT_TOKEN"},
    {"name": "GTM_APOLLO_API_KEY", "used_for": "live company sourcing",
     "required_for": "source='apollo'", "fallback": "APOLLO_API_KEY"},
    {"name": "GTM_DATA_DIR", "used_for": "where input files are read from",
     "required_for": "file based sources", "fallback": "process working directory"},
]


def _env(name: str, fallback: str | None = None) -> str:
    """Read a GTM_ prefixed variable, falling back to the bare name."""
    return os.getenv(name) or (os.getenv(fallback) if fallback else "") or ""


def _ok(**payload) -> dict:
    return {"ok": True, **payload}


def _fail(error: str, **payload) -> dict:
    return {"ok": False, "error": error, **payload}


# ---------------------------------------------------------------- discovery
def manifest() -> dict:
    """What this module offers. Static, safe to call at import or startup."""
    from . import __version__
    return {
        "name": "gtm-lead-qualifier",
        "version": __version__,
        "summary": ("Qualifies companies against a configurable ICP, scores them on "
                    "public climate and regulatory signals, writes results to "
                    "HubSpot, and drafts outreach that waits for human approval."),
        "operations": [
            {"id": "qualify", "function": "qualify", "writes": ["hubspot"]},
            {"id": "qualify_records", "function": "qualify_records", "writes": []},
        ],
        "cannot": [
            "contact anyone: this module qualifies and scores, outreach lives elsewhere",
            "scrape any website",
            "open its own database connection or web server",
        ],
        "env_vars": REQUIRED_ENV_VARS,
        "tables": ["gtm_audit"],
    }


def settings_schema() -> dict:
    """Accepted settings for qualify(), with types, for router validation."""
    from .pipeline import PipelineConfig
    types = {}
    for name, field in PipelineConfig.__dataclass_fields__.items():
        if name == "icp":
            continue
        annotation = str(field.type).replace("str | None", "string or null")
        types[name] = ("boolean" if annotation == "bool"
                       else "integer" if annotation == "int"
                       else "object" if "dict" in annotation
                       else "array" if "list" in annotation
                       else "string")
    return {"settings": types}


# ---------------------------------------------------------------- qualify
def qualify(
    *,
    input_path: Optional[str] = None,
    source: str = "csv",
    preset: Optional[str] = None,
    sbti_path: Optional[str] = None,
    cdp_path: Optional[str] = None,
    cdp_mode: str = "disclosure",
    aliases_path: Optional[str] = None,
    suppression_path: Optional[str] = None,
    cbam: bool = False,
    ets_path: Optional[str] = None,
    ets_index_path: Optional[str] = None,
    hubspot: bool = False,
    db: Any = None,
) -> dict:
    """Run the pipeline over a company file and return the full result.

    Returns a dict with: ok, summary (counts by verdict and tier), results (one
    entry per company, each carrying score_breakdown), enrichment, delivery,
    outreach, warnings, errors. Every value is a primitive, list or dict.

    ``db`` is the HUB's connection, used only if outreach drafting is on, since
    that is the part which writes state.
    """
    data_dir = _env("GTM_DATA_DIR")
    if data_dir and input_path and not os.path.isabs(input_path):
        input_path = os.path.join(data_dir, input_path)

    settings = {
        "source": source, "input_path": input_path, "preset": preset,
        "sbti_path": sbti_path, "cdp_path": cdp_path, "cdp_mode": cdp_mode,
        "aliases_path": aliases_path, "suppression_path": suppression_path,
        "cbam": cbam, "ets_path": ets_path, "ets_index_path": ets_index_path,
        "hubspot": hubspot,
    }
    settings = {k: v for k, v in settings.items() if v is not None}
    # These Nones are deliberate, so they survive the filter above: the HUB gets
    # results in the return value, and audit goes to the database, not a file.
    settings["out_path"] = None
    settings["audit_path"] = None
    result = _run_pipeline(settings, db=db)
    result["store"] = "database" if db is not None else "files"
    return result


def qualify_records(records: list, *, cbam: bool = False, db: Any = None) -> dict:
    """Qualify a list of company dicts the HUB already holds. Reads no files.

    Each record accepts: id, name, domain, country, sector, employees,
    revenue_eur, num_sites, contact_roles, and any signal fields already known.
    """
    if not isinstance(records, list):
        return _fail("records must be a list of company objects")
    return _run_pipeline({"source": "records", "cbam": cbam,
                          "out_path": None, "audit_path": None}, records, db=db)


# ---------------------------------------------------------------- drafts
