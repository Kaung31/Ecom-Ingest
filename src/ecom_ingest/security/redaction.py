"""PII / off-platform-contact redaction — enforces REDACT in code.

The compliance audit only *flags* contact details; this module actually removes
them. It runs at two points:
  1. at the ingestion boundary, so raw PII never enters pipeline state or the
     persisted checkpoints (data-retention safety);
  2. defensively over the context sent to the Claude API, so no contact detail
     ever leaves the machine (it was previously only "asked" to be removed in the
     prompt — never enforced).
"""

from ecom_ingest.agents.compliance import REDIRECT, TM_SYMBOLS

_PLACEHOLDER = "[redacted]"


def redact_pii(text: str) -> tuple[str, list[str]]:
    """Strip off-platform contact details and ™/® symbols. Returns (clean, actions)."""
    out = text or ""
    actions: list[str] = []
    if REDIRECT.search(out):
        out = REDIRECT.sub(_PLACEHOLDER, out)
        actions.append("Removed off-platform contact details (phone/email/links)")
    if TM_SYMBOLS.search(out):
        out = TM_SYMBOLS.sub("", out)
        actions.append("Removed ™/® symbols")
    return out, actions


def redact_mapping(d: dict) -> tuple[dict, list[str]]:
    """Redact every string value in a flat mapping (e.g. vision attributes)."""
    clean: dict = {}
    actions: list[str] = []
    for k, v in (d or {}).items():
        if isinstance(v, str):
            cv, a = redact_pii(v)
            clean[k] = cv
            actions.extend(a)
        else:
            clean[k] = v
    return clean, sorted(set(actions))
