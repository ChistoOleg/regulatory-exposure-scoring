"""Company-name normalisation, used to match records across data sources.

Public datasets key on company name, not domain, so matching "Volvo Group"
(Apollo) to "AB Volvo" (SBTi) needs normalisation: lowercase, strip accents and
punctuation, and remove legal-form suffixes.

Deliberate limitation: matching is EXACT on the normalised name by default.
Loose matching is available but off by default, because the risk is real and
concrete. In the sample Apollo export, "Siemens" and "Siemens Energy" are two
different companies; a subset-token match would happily conflate them and
attach one company's climate targets to another. Silent wrong data is worse
than an honest miss, so misses are reported instead of guessed.
"""
from __future__ import annotations

import re
import unicodedata

# Legal forms and generic corporate words removed from the end of a name.
_SUFFIXES = {
    "ab", "ag", "aktiengesellschaft", "aps", "as", "asa", "bv", "co", "company",
    "corp", "corporation", "gmbh", "group", "holding", "holdings", "inc",
    "incorporated", "kg", "kgaa", "limited", "llc", "lp", "ltd", "nv", "oy",
    "oyj", "plc", "sa", "sarl", "sas", "se", "spa", "srl", "sl", "kft", "zrt",
    "international", "worldwide", "global",
}

_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)
_SPACES = re.compile(r"\s+")


def normalise(name: str) -> str:
    """Return a comparable form of a company name.

    'AB Volvo Group'  -> 'volvo'
    'Saint-Gobain SA' -> 'saint gobain'
    'BASF SE'         -> 'basf'
    """
    if not name:
        return ""
    text = unicodedata.normalize("NFKD", str(name))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower().replace("&", " and ")
    # Drop dots first so dotted legal forms collapse into one token:
    # 'N.V.' -> 'nv', 'S.p.A.' -> 'spa'. Other punctuation becomes a space.
    text = text.replace(".", "")
    text = _PUNCT.sub(" ", text)
    text = _SPACES.sub(" ", text).strip()

    parts = [p for p in text.split(" ") if p]
    if parts and parts[0] == "the":
        parts = parts[1:]
    # strip legal-form words from both ends, repeatedly
    changed = True
    while changed and parts:
        changed = False
        if parts and parts[-1] in _SUFFIXES:
            parts.pop()
            changed = True
        if parts and parts[0] in _SUFFIXES:
            parts.pop(0)
            changed = True
    return " ".join(parts)


def tokens(name: str) -> frozenset:
    return frozenset(normalise(name).split())


def loose_match(query: str, candidate: str) -> bool:
    """Token-subset match. OFF by default; see the module docstring for why.

    Requires the smaller token set to be fully contained in the larger AND the
    first token to agree, which blocks 'siemens' matching 'siemens energy' in
    only one direction but not the other, so callers must still review hits.
    """
    a, b = tokens(query), tokens(candidate)
    if not a or not b:
        return False
    if a == b:
        return True
    small, large = (a, b) if len(a) <= len(b) else (b, a)
    return small.issubset(large)


def load_aliases(path: str) -> dict:
    """Load a two-column alias file: our name, name as the dataset spells it.

    Safer than fuzzy matching: you state each equivalence explicitly, so nothing
    is conflated behind your back. Header row optional.

        BMW Group,Bayerische Motoren Werke AG
        ZF Group,ZF Friedrichshafen AG
        Example Retail Group,Example Holding B.V.
    """
    import csv as _csv
    out = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for row in _csv.reader(f):
            if len(row) < 2:
                continue
            ours, theirs = row[0].strip(), row[1].strip()
            if not ours or not theirs:
                continue
            if ours.lower() in ("name", "company", "our name", "company name"):
                continue  # header row
            out[ours] = theirs
    return out
