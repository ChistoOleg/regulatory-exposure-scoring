"""The qualifier engine - the single entry point the company AI HUB calls.

Pipeline for each company:
    dedupe -> exclusions -> hard fit filters -> (insufficient data?) -> intent score -> verdict/tier

Public surface:
    Qualifier(config, suppression, audit).qualify(records) -> list[QualificationResult]
    qualify_companies(records, ...)  # convenience wrapper
Both accept a list of dicts (raw records) or Company objects.
"""
from __future__ import annotations

from datetime import datetime, timezone

from .config import ICPConfig
from .models import Company, QualificationResult, Verdict, Tier
from . import rules

_KEY_FIELDS = (
    "country", "sector", "_size", "_contacts", "num_sites", "has_net_zero_target",
    "sbti_committed", "published_esg_report", "eu_ets_installation", "cbam_exposed",
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Qualifier:
    def __init__(self, config: ICPConfig | None = None, suppression=None, audit=None):
        self.config = config or ICPConfig()
        self.suppression = suppression
        self.audit = audit

    # ---- public API ----
    def qualify(self, records) -> list[QualificationResult]:
        seen: set[str] = set()
        results: list[QualificationResult] = []
        for rec in records:
            company = rec if isinstance(rec, Company) else Company.from_record(rec)
            res = self.qualify_one(company, seen)
            results.append(res)
            if self.audit:
                self.audit.record({
                    "company_id": res.company_id, "domain": res.domain,
                    "verdict": res.verdict.value, "tier": res.tier.value,
                    "score": res.priority_score,
                })
        if self.audit:
            self.audit.record({"event": "batch_complete", "count": len(results)})
        return results

    def qualify_one(self, company: Company, seen: set[str]) -> QualificationResult:
        cfg = self.config
        dk = company.domain_key

        if dk and dk in seen:
            return self._result(company, Verdict.DROP, Tier.NONE, 0.0,
                                 ["EXCLUDED_DUPLICATE"], ["Duplicate of an earlier record"],
                                 [], "Skip - duplicate of earlier record")
        if dk:
            seen.add(dk)

        excls = rules.check_exclusions(company, cfg, self.suppression)
        if excls:
            codes = [c for c, _ in excls]
            reasons = [r for _, r in excls]
            return self._result(company, Verdict.DROP, Tier.NONE, 0.0, codes, reasons,
                                 [], self._exclusion_action(codes),
                                 segment=rules.segment_for(company.sector, cfg))

        geo = rules.check_geography(company, cfg)
        sector = rules.check_sector(company, cfg)
        size = rules.check_size(company, cfg)
        persona = rules.check_persona(company, cfg)
        checks = [geo, sector, size, persona]
        conf = self._confidence(company)
        segment = rules.segment_for(company.sector, cfg)

        fails = [c for c in checks if c.status == rules.FAIL]
        if fails:
            return self._result(company, Verdict.DISQUALIFIED, Tier.NONE, 0.0,
                                 [c.code for c in fails], [c.reason for c in fails],
                                 [c.name for c in fails], self._disqualify_action(fails),
                                 segment=segment, confidence=conf)

        fit_codes = [c.code for c in checks if c.status == rules.PASS]
        fit_reasons = [c.reason for c in checks if c.status == rules.PASS]

        critical_unknown = [c.name for c in (geo, sector, size) if c.status == rules.UNKNOWN]
        if critical_unknown:
            return self._result(company, Verdict.NEEDS_REVIEW, Tier.NONE, 0.0,
                                 ["NEEDS_REVIEW_MISSING_DATA"] + fit_codes,
                                 [f"Insufficient data: {', '.join(critical_unknown)} unknown"] + fit_reasons,
                                 [], "Enrich missing firmographics, then re-run",
                                 segment=segment, confidence=conf)

        score, sig_codes, sig_reasons = rules.score_signals(company, cfg)
        breakdown = getattr(rules.score_signals, "last_breakdown", {})
        rel = rules.relationship_markers(company, cfg)
        codes = fit_codes + sig_codes + [c for c, _ in rel]
        reasons = fit_reasons + sig_reasons + [r for _, r in rel]
        persona_unknown = persona.status == rules.UNKNOWN
        if persona_unknown:
            codes.append("FIT_PERSONA_UNKNOWN")
            reasons.append("Target persona not yet identified - enrich contacts")

        if score < cfg.tier_c_min:
            verdict, tier = Verdict.NURTURE, Tier.NONE
        else:
            verdict, tier = Verdict.QUALIFIED, self._tier_for(score)

        return self._result(company, verdict, tier, score, codes, reasons, [],
                            self._qualified_action(verdict, tier, persona_unknown,
                                                   [c for c, _ in rel]),
                            segment=segment, confidence=conf, breakdown=breakdown)

    # ---- helpers ----
    def _tier_for(self, score: float) -> Tier:
        cfg = self.config
        if score >= cfg.tier_a_min:
            return Tier.A
        if score >= cfg.tier_b_min:
            return Tier.B
        return Tier.C

    def _confidence(self, c: Company) -> float:
        present = 0
        for f in _KEY_FIELDS:
            if f == "_size":
                present += 1 if (c.employees is not None or c.revenue_eur is not None) else 0
            elif f == "_contacts":
                present += 1 if c.contact_roles else 0
            else:
                present += 1 if getattr(c, f) is not None else 0
        return round(present / len(_KEY_FIELDS), 2)

    @staticmethod
    def _exclusion_action(codes: list[str]) -> str:
        if "EXCLUDED_EXISTING_CUSTOMER" in codes:
            return "Suppress - already a customer / in pipeline"
        if "EXCLUDED_COMPETITOR_CUSTOMER" in codes:
            return "Suppress - competitor's customer (revisit as a switch play later)"
        if "EXCLUDED_SUPPRESSED" in codes:
            return "Suppress - on do-not-contact list"
        return "Suppress"

    @staticmethod
    def _disqualify_action(fails) -> str:
        names = {f.name for f in fails}
        if "geography" in names:
            return "Disqualify - outside target region"
        if "sector" in names:
            return "Disqualify - outside target sector"
        if "size" in names:
            return "Disqualify - below enterprise threshold"
        if "persona" in names:
            return "Disqualify - no reachable target persona"
        return "Disqualify"

    @staticmethod
    def _qualified_action(verdict: Verdict, tier: Tier, persona_unknown: bool,
                          relationship_codes=()) -> str:
        # An existing client is scored for expansion, not acquisition. Saying so
        # in the next action is what stops a customer landing in a cold sequence.
        if "RELATIONSHIP_EXISTING_CUSTOMER" in relationship_codes:
            base = "Existing client, route to account management for expansion"
            return base + (" (no cold outreach)" if verdict != Verdict.NURTURE
                           else " (low signal, no cold outreach)")
        if "RELATIONSHIP_COMPETITOR_CUSTOMER" in relationship_codes:
            return "Switch opportunity, currently with a competitor. Route to sales for a displacement play"
        if verdict == Verdict.NURTURE:
            base = "Nurture - fits ICP but few buying signals yet"
        elif tier == Tier.A:
            base = "Priority - route to AE for tailored outreach"
        elif tier == Tier.B:
            base = "Add to segment outreach sequence"
        else:
            base = "Add to lower-priority nurture"
        return base + (" · identify a target persona" if persona_unknown else "")

    @staticmethod
    def _result(company, verdict, tier, score, codes, reasons, failed, action,
                segment=None, confidence=0.0, breakdown=None) -> QualificationResult:
        return QualificationResult(
            company_id=company.id, name=company.name, domain=company.domain,
            verdict=verdict, tier=tier, priority_score=score, confidence=confidence,
            score_breakdown=breakdown or {},
            recommended_segment=segment, next_action=action,
            reason_codes=codes, reasons=reasons, failed_filters=failed,
            evaluated_at=_now(),
        )


def qualify_companies(records, config=None, suppression=None, audit=None):
    """Convenience wrapper - the simplest call the AI HUB can make."""
    return Qualifier(config=config, suppression=suppression, audit=audit).qualify(records)
