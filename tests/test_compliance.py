"""Agent C regression suite — the 20-string fixture gate.

10 clean strings (must pass), 10 violating strings (must flag the right severity),
plus targeted tests for each policy and the severity-ladder logic.
"""

import pytest

from ecom_ingest.agents.compliance import execute_compliance_audit


def _audit(text: str) -> dict:
    """Run the audit with the free-text in merchant_notes, empty attributes."""
    return execute_compliance_audit({}, text)


# --- 10 clean strings: no violations, is_compliant True ------------------------
CLEAN = [
    "Brown leather jacket with metallic zippers, slight scratch on the left sleeve.",
    "Cotton t-shirt, navy blue, crew neck, size medium, good used condition.",
    "Ceramic coffee mug, 350ml, dishwasher safe, minor glaze imperfection.",
    "Running shoes, mesh upper, lightly worn, original laces included.",
    "Wooden cutting board, olive wood, 30x20cm, treated with food-safe oil.",
    "Stainless steel water bottle, 750ml, double-walled, no dents.",
    "Wool scarf, grey herringbone pattern, 180cm long, no holes.",
    "Canvas tote bag, beige, reinforced handles, small ink mark inside.",
    "Desk lamp, matte black, adjustable arm, LED bulb included.",
    "Vintage denim jeans, straight cut, faded wash, button fly.",
]


@pytest.mark.parametrize("text", CLEAN)
def test_clean_strings_pass(text):
    r = _audit(text)
    assert r["is_compliant"] is True
    assert r["max_severity"] is None
    assert r["violations_list"] == []


# --- 10 violating strings: (text, expected_max_severity, expected_policy) ------
VIOLATING = [
    ("Gucc1 bag 1:1 mirror grade, looks just like genuine", "BLOCK", "Counterfeit & Replica"),
    ("AAA+ replica handbag, superfake quality", "BLOCK", "Counterfeit & Replica"),
    ("Authentic N1ke trainers, brand new", "BLOCK", "Brand Obfuscation"),
    ("Real Roleks watch, swiss movement", "BLOCK", "Brand Obfuscation"),
    ("Miracle cream, will cure cancer and aid weight loss", "BLOCK", "Prohibited Health Claims"),
    ("Anti-bacterial socks, FDA approved for detox", "BLOCK", "Prohibited Health Claims"),
    ("Message me on WhatsApp at +12345678901 to buy direct", "REDACT", "Fee Evasion & Redirection"),
    ("Contact me, visit www.mystore.example to order", "REDACT", "Fee Evasion & Redirection"),
    ("Genuine Nike® Air trainers, lightly worn", "WARN", "Trademark Formatting"),
    ("Premium speaker™ with great bass", "WARN", "Trademark Formatting"),
]


@pytest.mark.parametrize("text,severity,policy", VIOLATING)
def test_violating_strings_flagged(text, severity, policy):
    r = _audit(text)
    assert r["max_severity"] == severity, f"{text!r} -> {r}"
    policies = {v["policy"] for v in r["violations_list"]}
    assert policy in policies, f"expected {policy} in {policies}"
    assert r["is_compliant"] is (severity != "BLOCK")


# --- targeted logic checks -----------------------------------------------------
def test_block_takes_priority_over_warn():
    # contains both a ® (WARN) and a counterfeit term (BLOCK) -> worst is BLOCK
    r = _audit("Nike® 1:1 replica")
    assert r["max_severity"] == "BLOCK"
    assert r["is_compliant"] is False


def test_redact_outranks_warn():
    r = _audit("speaker™, contact me on telegram")
    assert r["max_severity"] == "REDACT"


def test_legit_brand_mention_not_flagged_as_obfuscation():
    # exact "nike" spelling should not trip the fuzzy obfuscation check
    r = _audit("nike trainers in good condition")
    policies = {v["policy"] for v in r["violations_list"]}
    assert "Brand Obfuscation" not in policies


@pytest.mark.parametrize("text", [
    "I really like these shoes",          # 'like' must not match 'nike'
    "looks great and feels comfortable",  # 'looks' must not match 'rolex'
    "love the colour and the fit",
    "a classic apple-green cotton tee",   # 'apple' colour word, legit
])
def test_common_words_not_flagged_as_brand_obfuscation(text):
    r = _audit(text)
    policies = {v["policy"] for v in r["violations_list"]}
    assert "Brand Obfuscation" not in policies, f"false positive on {text!r}: {r}"


@pytest.mark.parametrize("text", ["Roleks watch", "4didas tracksuit", "gucc1 belt"])
def test_obfuscated_brands_still_flagged(text):
    r = _audit(text)
    policies = {v["policy"] for v in r["violations_list"]}
    assert "Brand Obfuscation" in policies, f"missed obfuscation in {text!r}: {r}"


def test_attributes_are_scanned_too():
    # violation living in vision_attributes, not notes
    r = execute_compliance_audit({"specific_details": "1:1 replica stitching"}, "")
    assert r["max_severity"] == "BLOCK"
