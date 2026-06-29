"""CLI harness for an end-to-end pipeline run.

Usage:
  ecom-ingest [image_path] ["merchant notes"]
  uv run python -m ecom_ingest.cli [image_path] ["merchant notes"]
"""

import sys
import uuid

from ecom_ingest.config import settings
from ecom_ingest.log import get_logger
from ecom_ingest.pipeline.graph import build_pipeline
from ecom_ingest.security.redaction import redact_pii

log = get_logger(__name__)

DEFAULT_IMG = str(settings.project_root / "data" / "test_uploads" / "jacket.jpg")
DEFAULT_NOTES = "Slight scratch on sleeve, metallic zippers, retro styling."


def main() -> int:
    img = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_IMG
    raw_notes = sys.argv[2] if len(sys.argv) > 2 else DEFAULT_NOTES

    # Boundary redaction: strip PII before it enters pipeline state / checkpoints.
    notes, actions = redact_pii(raw_notes)
    if actions:
        log.info("Redacted at intake: %s", actions)

    graph = build_pipeline()
    config = {"configurable": {"thread_id": str(uuid.uuid4())}}

    final: dict = {}
    try:
        for event in graph.stream(
            {"raw_img_path": img, "merchant_notes": notes}, config, stream_mode="updates"
        ):
            node, update = next(iter(event.items()))
            print(f"✓ {node}: {list(update.keys())}")
            final.update(update)
    except Exception as e:  # noqa: BLE001 - boundary handler: report cleanly, don't dump a traceback
        log.exception("Pipeline failed")
        print(f"\nPipeline error: {e}")
        return 1

    print("\n--- result ---")
    if final.get("rejection_reason"):
        print(f"BLOCKED: {final['rejection_reason']}")
    else:
        listing = final.get("seo_optimized_listing", {})
        print(f"Title: {listing.get('seo_title')}")
        print(f"Price: £{listing.get('suggested_price_gbp')}")
        print(f"Rationale: {listing.get('strategic_pricing_rationale')}")
        if final.get("api_usage"):
            print(f"API usage: {final['api_usage']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
