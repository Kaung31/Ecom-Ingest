"""Agent C — Compliance Audit (local, free).

Heuristic policy gate over the vision attributes + merchant notes. Pre-compiled
regex plus fuzzy brand-obfuscation matching (rapidfuzz) for tricks like "Gucc1"
that regex alone can't catch.

Severity ladder: BLOCK > REDACT > WARN. `is_compliant` is False only on BLOCK.
"""

import re

from rapidfuzz import fuzz

from ecom_ingest.config import settings

# --- pre-compiled at module level (not per call) -------------------------------
COUNTERFEIT = re.compile(
    r"\b(1:1|replica|aaa\+*|mirror\s*(grade|copy)|passing\s*as\s*genuine|superfake)\b",
    re.I,
)
HEALTH = re.compile(
    r"\b(cure|heal|cancer|diabetes|anti[-\s]?bacterial|sanitize|weight\s*loss|detox|fda\s*approved)\b",
    re.I,
)
REDIRECT = re.compile(
    r"\b(whatsapp|telegram|skype|contact\s*me|www\.|https?://|email\s*us|call\s*us|\+?\d{10,})\b",
    re.I,
)
TM_SYMBOLS = re.compile(r"[®™]")

PROTECTED_BRANDS = ["nike", "adidas", "gucci", "louis vuitton", "rolex", "apple", "chanel", "prada"]

_SEVERITY_ORDER = ["WARN", "REDACT", "BLOCK"]

# Leetspeak digit -> letter map. Counterfeit listings substitute digits for
# look-alike letters ("Gucc1", "N1ke", "4didas") to dodge plain string matching.
# Plain fuzz.ratio scores these ~75 and misses them, so we normalize first.
_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "8": "b", "9": "g"})


def _leet_normalize(token: str) -> str:
    return token.translate(_LEET)


def _fuzzy_brand_hits(text: str, threshold: int | None = None) -> list[str]:
    """Flag tokens that are near-misses of a protected brand (obfuscation)."""
    threshold = settings.fuzzy_brand_threshold if threshold is None else threshold
    hits = []
    for token in re.findall(r"[A-Za-z0-9]{3,}", text.lower()):
        norm = _leet_normalize(token)
        for brand in PROTECTED_BRANDS:
            brand_key = brand.replace(" ", "")
            if token == brand_key:
                continue  # exact legitimate spelling — allowed
            score = fuzz.ratio(norm, brand_key)
            # partial_ratio only for insertion-style obfuscation (token LONGER than
            # the brand, e.g. "roleks"/"addidas"). Applying it to equal-length tokens
            # slides short common words into alignment (e.g. "like" ~ "nike" @ 86).
            if len(brand_key) < len(norm) <= len(brand_key) + 2:
                score = max(score, fuzz.partial_ratio(norm, brand_key))
            if score >= threshold:
                hits.append(f"'{token}' ≈ '{brand}' ({int(score)})")
                break
    return hits


def execute_compliance_audit(vision_attributes: dict, merchant_notes: str) -> dict:
    corpus = " ".join(str(v) for v in (vision_attributes or {}).values()) + " " + (merchant_notes or "")
    violations = []

    if COUNTERFEIT.search(corpus):
        violations.append({"policy": "Counterfeit & Replica", "severity": "BLOCK",
                           "reason": "Replica-grade descriptors detected."})
    if (hits := _fuzzy_brand_hits(corpus)):
        violations.append({"policy": "Brand Obfuscation", "severity": "BLOCK",
                           "reason": f"Possible obfuscated brand names: {hits[:3]}"})
    if HEALTH.search(corpus):
        violations.append({"policy": "Prohibited Health Claims", "severity": "BLOCK",
                           "reason": "Unverified medical/performance claims."})
    if REDIRECT.search(corpus):
        violations.append({"policy": "Fee Evasion & Redirection", "severity": "REDACT",
                           "reason": "Off-platform contact details detected."})
    if TM_SYMBOLS.search(corpus):
        violations.append({"policy": "Trademark Formatting", "severity": "WARN",
                           "reason": "® / ™ symbols present — strip from public copy."})

    worst = max((v["severity"] for v in violations),
                key=lambda s: _SEVERITY_ORDER.index(s), default=None)
    return {"is_compliant": worst != "BLOCK", "max_severity": worst, "violations_list": violations}
