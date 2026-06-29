"""Fault-tolerance drill: kill the pipeline at the paid SEO node, then resume.

Proves the SqliteSaver checkpoint lets a crashed run resume at `seo` WITHOUT
re-running the expensive local nodes (vision/pricing/compliance).

We instrument vision/pricing with call counters and force the SEO node to fail
on the first run (simulating a network cut / API outage). On resume via
`graph.stream(None, config)`, only `seo` should execute and the counters must
stay at 1.

Usage: uv run python scripts/kill_resume_drill.py
"""

import uuid

import ecom_ingest.pipeline.graph as G
from ecom_ingest.config import settings

calls = {"vision": 0, "pricing": 0}
_real_vision = G.extract_visual_features
_real_pricing = G.search_catalog_and_estimate_price
_real_seo = G.generate_seo_listing


def _counting_vision(*a, **k):
    calls["vision"] += 1
    return _real_vision(*a, **k)


def _counting_pricing(*a, **k):
    calls["pricing"] += 1
    return _real_pricing(*a, **k)


def _failing_seo(*a, **k):
    raise RuntimeError("simulated SEO/API failure (network cut)")


def main() -> int:
    # patch the names the node functions resolve against (graph module namespace)
    G.extract_visual_features = _counting_vision
    G.search_catalog_and_estimate_price = _counting_pricing

    graph = G.build_pipeline()
    config = {"configurable": {"thread_id": f"drill-{uuid.uuid4().hex[:8]}"}}
    inputs = {"raw_img_path": str(settings.project_root / "data/test_uploads/sneaker.jpg"),
              "merchant_notes": "Worn a few times, soles clean."}

    print("=== RUN 1: pipeline runs, SEO node forced to fail ===")
    G.generate_seo_listing = _failing_seo
    try:
        for ev in graph.stream(inputs, config, stream_mode="updates"):
            print("  ran node:", next(iter(ev)))
    except Exception as e:
        print(f"  run 1 crashed as expected: {type(e).__name__}: {e}")

    snap = graph.get_state(config)
    have = [k for k in ("vision_attributes", "pricing_recommendation",
                        "compliance_validation", "seo_optimized_listing")
            if snap.values.get(k)]
    print(f"  checkpoint persisted: {have}")
    print(f"  next node to run on resume: {snap.next}")
    print(f"  call counts after run 1: {calls}")

    print("\n=== RUN 2: resume with graph.stream(None, config) ===")
    G.generate_seo_listing = _real_seo  # 'network' restored
    resumed_nodes = []
    for ev in graph.stream(None, config, stream_mode="updates"):
        node = next(iter(ev))
        resumed_nodes.append(node)
        print("  ran node:", node)
    print(f"  call counts after run 2: {calls}")

    final = graph.get_state(config).values
    ok = (calls["vision"] == 1 and calls["pricing"] == 1
          and resumed_nodes == ["seo"]
          and final.get("seo_optimized_listing"))
    print()
    if ok:
        print("DRILL PASS ✓ resumed at 'seo' only; vision/pricing NOT re-run; listing produced.")
        print("  title:", final["seo_optimized_listing"]["seo_title"])
        return 0
    print("DRILL FAIL ✗", {"calls": calls, "resumed_nodes": resumed_nodes})
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
