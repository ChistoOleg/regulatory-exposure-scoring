"""The enricher: merges public signals into records before qualification.

Sits between the data source and the qualifier:

    provider records -> Enricher -> qualifier -> sink

Two rules that keep the data trustworthy:

  1. Enrichment never overwrites a value already present. If the input file says
     something, the input file wins; enrichment only fills blanks.
  2. Nothing is invented. A source that cannot match a company returns nothing,
     the field stays unknown, and the miss is counted in the report so it can be
     reviewed. Inferred sources are counted separately from evidence.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class EnrichmentReport:
    total: int = 0
    matched: dict = field(default_factory=dict)          # source name -> count
    fields_filled: dict = field(default_factory=dict)    # field name -> count
    inferred_sources: list = field(default_factory=list)
    unmatched: list = field(default_factory=list)        # companies with no signal at all

    def render(self) -> str:
        lines = [f"Enrichment: {self.total} companies"]
        if not self.matched:
            lines.append("  no sources configured")
        for source, count in self.matched.items():
            tag = "  (inferred)" if source in self.inferred_sources else ""
            pct = (count / self.total * 100) if self.total else 0
            lines.append(f"  {source:<18} matched {count}/{self.total} ({pct:.0f}%){tag}")
        if self.fields_filled:
            lines.append("  fields filled: " + ", ".join(
                f"{k} x{v}" for k, v in sorted(self.fields_filled.items())))
        if self.unmatched:
            shown = ", ".join(self.unmatched[:8])
            more = f" and {len(self.unmatched) - 8} more" if len(self.unmatched) > 8 else ""
            lines.append(f"  no signals found for {len(self.unmatched)}: {shown}{more}")
        return "\n".join(lines)


class Enricher:
    def __init__(self, sources=None):
        self.sources = list(sources or [])

    def describe(self) -> list:
        return [s.describe() for s in self.sources if hasattr(s, "describe")]

    def enrich(self, records) -> tuple:
        report = EnrichmentReport(total=0)
        report.inferred_sources = [s.name for s in self.sources
                                   if getattr(s, "inferred", False)]
        out = []
        for record in records:
            report.total += 1
            enriched = dict(record)
            got_any = False
            for source in self.sources:
                signals = source.signals_for(enriched) or {}
                applied = False
                for key, value in signals.items():
                    # rule 1: never overwrite what the input already stated
                    if enriched.get(key) in (None, ""):
                        enriched[key] = value
                        report.fields_filled[key] = report.fields_filled.get(key, 0) + 1
                        applied = True
                if signals:
                    report.matched[source.name] = report.matched.get(source.name, 0) + 1
                    got_any = got_any or applied or bool(signals)
            if not got_any:
                report.unmatched.append(record.get("name") or record.get("domain") or "?")
            out.append(enriched)
        for source in self.sources:
            report.matched.setdefault(source.name, 0)
        return out, report
