"""The GTM pipeline: one entry point that runs the whole agent.

This is the module the AI HUB calls. Everything the agent does sits behind a
single function, takes a plain dict of settings, and returns a plain dict of
results, so the orchestrator needs no knowledge of what is inside.

    from gtm_qualifier import run_pipeline

    result = run_pipeline({
        "source": "provider",
        "input_path": "apollo_export.csv",
        "preset": "apollo",
        "sbti_path": "companies-excel.xlsx",
        "cbam": True,
        "ets_index_path": "sample_data/ets_sector_index.csv",
    })
    print(result["summary"])

Stages, each skippable:

    load -> enrich -> qualify -> deliver

Safety properties that hold no matter how it is called:

  * Nothing here contacts a prospect. This module qualifies and scores; outreach
    is a separate concern owned elsewhere in the HUB.
  * Missing credentials disable a stage rather than failing the run, so a HUB
    call with no HubSpot token still qualifies and returns.
  * Every score carries its derivation, so no figure is shown without a basis.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone

from .config import ICPConfig
from .models import Company, Verdict
from .qualifier import Qualifier
from .suppression import SuppressionList
from .audit import AuditLog
from .datasources import CSVDataSource, ProviderCSVDataSource, ApolloDataSource
from .sinks import FileSink, HubSpotSink
from .enrichment import (Enricher, SBTiSignalSource, CBAMSignalSource,
                         CDPSignalSource, ETSFileSignalSource, ETSSectorInference,
                         load_aliases)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class PipelineConfig:
    """Everything the pipeline needs. Every field has a safe default."""
    # ---- where companies come from ----
    source: str = "csv"                    # csv | provider | apollo | records
    input_path: str | None = None
    preset: str | None = None              # provider preset: apollo, cognism, sbti
    mapping: dict | None = None
    apollo_locations: list | None = None
    apollo_keywords: list | None = None
    apollo_min_employees: int = 1000
    apollo_pages: int = 1

    # ---- enrichment ----
    sbti_path: str | None = None
    sbti_name_column: str | None = None
    sbti_fuzzy: bool = False
    aliases_path: str | None = None
    cbam: bool = False
    cdp_path: str | None = None
    cdp_score_column: str | None = None
    cdp_mode: str = "disclosure"
    ets_path: str | None = None
    ets_index_path: str | None = None   # EEA ETS sector pressure index CSV

    # ---- qualification ----
    icp: ICPConfig | None = None
    suppression_path: str | None = None
    audit_path: str | None = "audit.log.jsonl"

    # ---- delivery ----
    out_path: str | None = None
    out_format: str = "json"
    hubspot: bool = False
    hubspot_ensure_properties: bool = False


    @classmethod
    def from_dict(cls, data: dict) -> "PipelineConfig":
        known = {f for f in cls.__dataclass_fields__}
        unknown = set(data) - known
        if unknown:
            raise ValueError(f"Unknown pipeline settings: {sorted(unknown)}")
        return cls(**data)


@dataclass
class PipelineResult:
    ok: bool = True
    started_at: str = ""
    finished_at: str = ""
    stages: list = field(default_factory=list)
    summary: dict = field(default_factory=dict)
    results: list = field(default_factory=list)      # qualification results, as dicts
    enrichment: dict | None = None
    delivery: dict | None = None
    warnings: list = field(default_factory=list)
    errors: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


class GTMPipeline:
    """Runs the agent end to end. Construct once, call run() as often as needed."""

    def __init__(self, config: PipelineConfig | dict | None = None, db=None):
        # The HUB's database connection, or None for local files. Never opened
        # here: whoever owns it, opens and closes it.
        self.db = db
        self._ets_pressure = None
        if isinstance(config, dict):
            config = PipelineConfig.from_dict(config)
        self.config = config or PipelineConfig()

    # ------------------------------------------------------------ stages
    def _load(self, records=None) -> list:
        cfg = self.config
        if records is not None:
            return list(records)
        if cfg.source == "records":
            raise ValueError("source='records' requires records to be passed to run()")
        if cfg.source == "apollo":
            key = os.environ.get("APOLLO_API_KEY")
            if not key:
                raise ValueError("source='apollo' needs APOLLO_API_KEY in the environment")
            return list(ApolloDataSource(
                key, locations=cfg.apollo_locations, keywords=cfg.apollo_keywords,
                min_employees=cfg.apollo_min_employees, max_pages=cfg.apollo_pages,
            ).fetch())
        if not cfg.input_path:
            raise ValueError(f"source='{cfg.source}' needs input_path")
        if cfg.source == "provider":
            return list(ProviderCSVDataSource(
                cfg.input_path, preset=cfg.preset, mapping=cfg.mapping).fetch())
        return list(CSVDataSource(cfg.input_path).fetch())

    def _build_enricher(self, result: PipelineResult):
        cfg = self.config
        sources = []
        if cfg.sbti_path:
            aliases = load_aliases(cfg.aliases_path) if cfg.aliases_path else None
            sources.append(SBTiSignalSource(
                cfg.sbti_path, name_column=cfg.sbti_name_column,
                fuzzy=cfg.sbti_fuzzy, aliases=aliases))
        if cfg.ets_path:
            sources.append(ETSFileSignalSource(cfg.ets_path))
        if cfg.ets_index_path:
            from .enrichment.ets_sector import ETSSectorPressureSource
            try:
                ets_source = ETSSectorPressureSource(cfg.ets_index_path)
                self._ets_pressure = ets_source
                result.warnings.append(
                    "EU ETS pressure is measured per sector and country, not per "
                    "company. It shows what carbon costs that sector, not that this "
                    "company holds a permit.")
            except FileNotFoundError as e:
                self._ets_pressure = None
                result.warnings.append(str(e))
        if cfg.cdp_path:
            aliases = load_aliases(cfg.aliases_path) if cfg.aliases_path else None
            sources.append(CDPSignalSource(
                cfg.cdp_path, score_column=cfg.cdp_score_column,
                mode=cfg.cdp_mode, aliases=aliases))
            if not (cfg.icp or ICPConfig()).signal_weights.get("cdp"):
                result.warnings.append(
                    "A CDP source was supplied but the 'cdp' signal weight is 0, so "
                    "it is recorded without affecting the score. Set the weight and "
                    "rebalance the others to total 100.")
        if cfg.cbam:
            sources.append(CBAMSignalSource())
        return Enricher(sources) if sources else None

    def _deliver(self, results, result: PipelineResult) -> dict:
        cfg = self.config
        out = {}
        if cfg.out_path:
            FileSink(cfg.out_path, cfg.out_format).write(results)
            out["file"] = {"path": cfg.out_path, "format": cfg.out_format,
                           "records": len(results)}
        if cfg.hubspot:
            token = os.environ.get("HUBSPOT_TOKEN")
            if not token:
                result.warnings.append(
                    "hubspot was requested but HUBSPOT_TOKEN is not set, so the "
                    "write back was skipped.")
                out["hubspot"] = {"skipped": "no token"}
            else:
                sink = HubSpotSink(access_token=token)
                if cfg.hubspot_ensure_properties:
                    sink.ensure_properties()
                out["hubspot"] = sink.write(results)
        return out

    def _audit_log(self) -> AuditLog:
        if self.db is not None:
            from .storage import SqlStore
            return AuditLog(store=SqlStore(self.db))
        return AuditLog(self.config.audit_path)

    # ------------------------------------------------------------ run
    def run(self, records=None) -> PipelineResult:
        cfg = self.config
        result = PipelineResult(started_at=_now())

        try:
            records = self._load(records)
            result.stages.append({"stage": "load", "records": len(records)})
        except Exception as e:  # noqa: BLE001
            result.ok = False
            result.errors.append(f"load failed: {e}")
            result.finished_at = _now()
            return result

        try:
            enricher = self._build_enricher(result)
            if enricher:
                records, report = enricher.enrich(records)
                result.enrichment = {
                    "sources": enricher.describe(),
                    "matched": report.matched,
                    "fields_filled": report.fields_filled,
                    "inferred_sources": report.inferred_sources,
                    "unmatched_count": len(report.unmatched),
                    "unmatched_sample": report.unmatched[:10],
                }
                result.stages.append({"stage": "enrich", "matched": report.matched})
        except Exception as e:  # noqa: BLE001
            result.warnings.append(f"enrichment skipped: {e}")

        # Attach measured ETS sector pressure. Kept separate from the enrichment
        # sources because it is not a company level fact: it describes the sector
        # and country the company sits in, and it says so in its own payload.
        if self._ets_pressure is not None:
            # enrichment stays None when no other source ran, so make it a dict
            # before writing into it. Without this the whole run failed whenever
            # the ETS index was the only enrichment supplied.
            if result.enrichment is None:
                result.enrichment = {}
            matched = 0
            for rec in records:
                found = self._ets_pressure.lookup(rec.get("country"), rec.get("sector"))
                if found:
                    rec["ets_sector_pressure"] = found
                    matched += 1
            result.enrichment.setdefault("matched", {})["ets_pressure"] = matched
            result.stages.append({"stage": "ets_pressure",
                                  "matched": matched,
                                  "coverage": self._ets_pressure.coverage()})

        try:
            suppression = (SuppressionList.from_csv(cfg.suppression_path)
                           if cfg.suppression_path else SuppressionList())
            qualifier = Qualifier(config=cfg.icp or ICPConfig(), suppression=suppression,
                                  audit=self._audit_log())
            qualified = qualifier.qualify(records)
            result.results = [r.to_dict() for r in qualified]
            counts = {}
            tiers = {}
            for r in qualified:
                counts[r.verdict.value] = counts.get(r.verdict.value, 0) + 1
                if r.verdict == Verdict.QUALIFIED:
                    tiers[r.tier.value] = tiers.get(r.tier.value, 0) + 1
            result.summary = {"total": len(qualified), "verdicts": counts, "tiers": tiers}
            result.stages.append({"stage": "qualify", **result.summary})
        except Exception as e:  # noqa: BLE001
            result.ok = False
            result.errors.append(f"qualification failed: {e}")
            result.finished_at = _now()
            return result

        try:
            result.delivery = self._deliver(qualified, result)
            if result.delivery:
                result.stages.append({"stage": "deliver", **result.delivery})
        except Exception as e:  # noqa: BLE001
            result.warnings.append(f"delivery failed: {e}")


        result.finished_at = _now()
        return result


def run_pipeline(config=None, records=None, db=None) -> dict:
    """The single call the AI HUB makes. Returns a plain dict.

    Never raises for ordinary failures: the returned dict carries ok, errors and
    warnings so the orchestrator can decide what to do without exception
    handling across a process boundary.
    """
    try:
        pipeline = GTMPipeline(config, db=db)
    except Exception as e:  # noqa: BLE001
        return PipelineResult(ok=False, started_at=_now(), finished_at=_now(),
                              errors=[f"bad configuration: {e}"]).to_dict()
    return pipeline.run(records).to_dict()
