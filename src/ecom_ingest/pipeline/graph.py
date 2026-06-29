"""LangGraph orchestration.

vision -> pricing -> compliance -> (conditional) -> seo | reject.
BLOCK-severity compliance skips the paid Claude call entirely (cost guard).
State is checkpointed to settings.checkpoint_db via SqliteSaver for resume.
"""

import sqlite3
from typing import Any

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy

from ecom_ingest.agents.compliance import execute_compliance_audit
from ecom_ingest.agents.pricing import search_catalog_and_estimate_price
from ecom_ingest.agents.seo import generate_seo_listing
from ecom_ingest.agents.vision import extract_visual_features
from ecom_ingest.config import settings
from ecom_ingest.pipeline.state import IngestionState


def vision_node(state: IngestionState) -> dict[str, Any]:
    r = extract_visual_features(state["raw_img_path"])
    return {"spatial_bbox": r["spatial_crop"], "cropped_img_path": r["cropped_image_path"],
            "vision_attributes": r["vision_attributes"]}


def pricing_node(state: IngestionState) -> dict[str, Any]:
    attrs = state.get("vision_attributes") or {}
    attr_text = " ".join(str(v) for v in attrs.values()).strip() or None
    r = search_catalog_and_estimate_price(state["cropped_img_path"], attr_text=attr_text)
    return {"pricing_recommendation": r["recommended_price"],
            "similar_catalog_items": r["matched_catalog_items"]}


def compliance_node(state: IngestionState) -> dict[str, Any]:
    return {"compliance_validation": execute_compliance_audit(
        state["vision_attributes"], state["merchant_notes"])}


def seo_node(state: IngestionState) -> dict[str, Any]:
    ctx = {"vision_attributes": state["vision_attributes"],
           "estimated_price_gbp": state["pricing_recommendation"],
           "catalog_comps": state["similar_catalog_items"],
           "merchant_notes": state["merchant_notes"],
           "compliance_report": state["compliance_validation"]}
    r = generate_seo_listing(ctx)
    return {"seo_optimized_listing": r["listing"], "api_usage": r["usage"]}


def reject_node(state: IngestionState) -> dict[str, Any]:
    violations = state["compliance_validation"]["violations_list"]
    return {"rejection_reason": "; ".join(
        v["reason"] for v in violations if v["severity"] == "BLOCK")}


def route_after_compliance(state: IngestionState) -> str:
    return "reject" if state["compliance_validation"]["max_severity"] == "BLOCK" else "seo"


def _build_builder() -> StateGraph:
    builder = StateGraph(IngestionState)
    builder.add_node("vision", vision_node)
    builder.add_node("pricing", pricing_node)
    builder.add_node("compliance", compliance_node)
    builder.add_node("seo", seo_node, retry_policy=RetryPolicy(max_attempts=3))
    builder.add_node("reject", reject_node)

    builder.add_edge(START, "vision")
    builder.add_edge("vision", "pricing")
    builder.add_edge("pricing", "compliance")
    builder.add_conditional_edges("compliance", route_after_compliance,
                                  {"seo": "seo", "reject": "reject"})
    builder.add_edge("seo", END)
    builder.add_edge("reject", END)
    return builder


def build_pipeline():
    """Compile the graph with a persistent SQLite checkpointer.

    Uses a long-lived sqlite3 connection (check_same_thread=False so Streamlit's
    worker threads can share it).
    """
    conn = sqlite3.connect(str(settings.checkpoint_db), check_same_thread=False)
    return _build_builder().compile(checkpointer=SqliteSaver(conn))
