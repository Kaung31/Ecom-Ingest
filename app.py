"""Streamlit dashboard — driven by the real compiled graph (never mocked).

Launch with:  uv run streamlit run app.py
"""

import streamlit as st

from ecom_ingest.pipeline.graph import build_pipeline
from ecom_ingest.security.redaction import redact_pii
from ecom_ingest.security.uploads import UploadError, save_validated_image

st.set_page_config(page_title="Multimodal Ingest Panel", layout="wide")
st.title("E-Commerce Ingestion Dashboard")


@st.cache_resource  # build graph + load models once per server process
def get_graph():
    return build_pipeline()


NODE_LABELS = {
    "vision": "Agent A — YOLO + Qwen2.5-VL extraction",
    "pricing": "Agent B — ChromaDB similarity & pricing",
    "compliance": "Agent C — heuristic policy audit",
    "seo": "Agent D — Claude listing generation",
    "reject": "Listing blocked by compliance",
}

# Haiku 4.5 per-MTok rates (USD): input $1, cache write ~$1.25, cache read ~$0.10, output $5.
_RATES = {"in": 1.0, "cache_write": 1.25, "cache_read": 0.10, "out": 5.0}


def _run_cost(u: dict) -> float:
    return sum(u.get(k, 0) * rate for k, rate in _RATES.items()) / 1e6


left, right = st.columns([1, 1])

with left:
    up = st.file_uploader("Upload Product Photo", type=["jpg", "jpeg", "png"])
    notes = st.text_area("Merchant Notes",
                         placeholder="E.g., slight scratch on sleeve, metallic zippers")
    go = st.button("Execute Pipeline", type="primary", disabled=up is None)
    if up:
        st.image(up, caption="Uploaded", width=320)

with right:
    if go and up:
        # 1. Validate + persist the upload safely (size cap, format, bomb guard).
        try:
            img_path = save_validated_image(up.getvalue())
        except UploadError as e:
            st.error(f"Upload rejected: {e}")
            st.stop()

        # 2. Boundary redaction: raw PII never enters pipeline state / checkpoints.
        clean_notes, redaction_actions = redact_pii(notes or "")
        if redaction_actions:
            st.info("Redacted from notes before processing: " + "; ".join(redaction_actions))

        graph = get_graph()
        config = {"configurable": {"thread_id": img_path.stem}}
        final: dict = {}
        try:
            with st.status("Running ingestion pipeline...", expanded=True) as status:
                for event in graph.stream(
                    {"raw_img_path": str(img_path), "merchant_notes": clean_notes},
                    config, stream_mode="updates",
                ):
                    node, update = next(iter(event.items()))
                    status.update(label=NODE_LABELS.get(node, node))
                    st.write(f"✅ {NODE_LABELS.get(node, node)}")
                    final.update(update)
                status.update(label="Pipeline complete", state="complete")
        except Exception as e:  # noqa: BLE001 - boundary handler
            st.error(f"Pipeline error: {e}")
            st.stop()
        finally:
            img_path.unlink(missing_ok=True)  # always clean up the temp upload

        if final.get("rejection_reason"):
            st.error(f"🚫 Blocked: {final['rejection_reason']}")
        elif (listing := final.get("seo_optimized_listing")):
            st.success("Listing ready to publish")
            rec = final.get("pricing_recommendation")  # authoritative low-confidence signal
            if rec is None:
                st.metric("Suggested Price", "—")
                st.warning("No confident price: no close catalogue match found. "
                           "Review and set manually.")
            else:
                st.metric("Suggested Price", f"£{(listing.get('suggested_price_gbp') or rec):.2f}")
            st.text_input("SEO Title", listing["seo_title"])
            st.text_area("Bullets", "\n".join(f"• {b}" for b in listing["bullet_features"]))
            st.text_area("Marketing Copy", listing["marketing_copy"])
            st.caption(listing["strategic_pricing_rationale"])
            if listing.get("compliance_actions_applied"):
                st.caption("Compliance actions: " + "; ".join(listing["compliance_actions_applied"]))
            with st.expander("Catalog comps & pipeline internals"):
                st.json({"comps": final.get("similar_catalog_items"),
                         "vision": final.get("vision_attributes"),
                         "compliance": final.get("compliance_validation")})
            if (u := final.get("api_usage")):
                st.caption(f"API cost this run: ${_run_cost(u):.4f} "
                           f"(cache read: {u.get('cache_read', 0):,} tokens)")
