"""Public-signal enrichment: fills sustainability signals from free sources.

Provider data (Apollo, Cognism) carries firmographics but no sustainability
signals, so companies pass the fit filters and then score zero. This package
closes that gap using free public data.

    from gtm_qualifier.enrichment import Enricher, SBTiSignalSource, CBAMSignalSource

    enricher = Enricher([SBTiSignalSource("sbti.xlsx"), CBAMSignalSource()])
    records, report = enricher.enrich(records)
    print(report.render())
"""
from .enricher import Enricher, EnrichmentReport
from .sbti import SBTiSignalSource
from .cbam import CBAMSignalSource
from .cdp import CDPSignalSource, maturity_gap
from .ets import ETSFileSignalSource, ETSSectorInference
from .names import normalise, load_aliases
from .tabular import read_table

__all__ = [
    "Enricher", "EnrichmentReport", "SBTiSignalSource", "CBAMSignalSource",
    "CDPSignalSource", "maturity_gap",
    "ETSFileSignalSource", "ETSSectorInference", "normalise", "load_aliases",
    "read_table",
]
