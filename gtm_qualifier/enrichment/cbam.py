"""CBAM exposure, derived from sector rather than looked up.

CBAM (the EU Carbon Border Adjustment Mechanism) is not a register of companies,
it is a list of covered GOODS: cement, iron and steel, aluminium, fertilisers,
electricity, and hydrogen. So exposure is derived from what a company makes, not
fetched from a database. No file needed.

Scope note, deliberately conservative: only producers of the covered goods are
flagged. Downstream users (an automotive group buying steel, for example) carry
indirect CBAM cost exposure, but flagging them automatically would overstate the
signal, so they are left UNKNOWN for a human to judge.
"""
from __future__ import annotations

# sector keywords -> directly covered by CBAM
_CBAM_KEYWORDS = (
    "cement", "clinker", "steel", "iron", "aluminium", "aluminum", "metallurg",
    "fertiliser", "fertilizer", "ammonia", "hydrogen", "electricity generation",
    "power generation",
)


class CBAMSignalSource:
    name = "cbam"

    def describe(self) -> str:
        return "CBAM: derived from sector (covered goods only, no data file needed)"

    def signals_for(self, record: dict) -> dict:
        sector = str(record.get("sector") or "").lower()
        if not sector:
            return {}
        if any(k in sector for k in _CBAM_KEYWORDS):
            return {"cbam_exposed": "true"}
        return {}
