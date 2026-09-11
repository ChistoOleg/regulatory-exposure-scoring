"""GTM lead qualifier: filters, scores and explains companies against the ICP.
Single entry point for the AI HUB:

    from gtm_qualifier import run_pipeline
    result = run_pipeline({"source": "provider", "input_path": "export.csv",
                           "preset": "apollo", "cbam": True})

Lower level pieces, if a caller wants one stage rather than the whole chain:

    from gtm_qualifier import qualify_companies, Qualifier, ICPConfig
    from gtm_qualifier import Company, QualificationResult, Verdict, Tier
"""
from .models import Company, QualificationResult, Verdict, Tier
from .config import ICPConfig
from .qualifier import Qualifier, qualify_companies
from .suppression import SuppressionList
from .audit import AuditLog
from .pipeline import GTMPipeline, PipelineConfig, PipelineResult, run_pipeline

__all__ = [
    "Company", "QualificationResult", "Verdict", "Tier", "ICPConfig",
    "Qualifier", "qualify_companies", "SuppressionList", "AuditLog",
    "GTMPipeline", "PipelineConfig", "PipelineResult", "run_pipeline",
]
__version__ = "0.5.0"
