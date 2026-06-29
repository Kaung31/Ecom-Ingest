"""FastAPI SSE wrapper around the LangGraph pipeline (build brief §6.2).

Exposes the existing `graph.stream()` over Server-Sent Events — one event per
node transition — so the web BFF can stream a live agent run. The Streamlit
dashboard is replaced by this; the agent logic is NOT rebuilt.

Run locally:   uv run uvicorn server.sse_app:app --port 8011
"""
import json
import tempfile
import time
import uuid
from pathlib import Path
from typing import Iterator

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from PIL import Image

from ecom_ingest.pipeline.graph import build_pipeline

app = FastAPI(title="Ecom-Ingest SSE")

MAX_UPLOAD_BYTES = 15 * 1024 * 1024
ALLOWED = {"image/jpeg", "image/png", "image/webp"}
# Haiku 4.5 per-MTok rates (USD).
_RATES = {"in": 1.0, "cache_write": 1.25, "cache_read": 0.10, "out": 5.0}

_graph = None


def _pipeline():
    global _graph
    if _graph is None:
        _graph = build_pipeline()
    return _graph


def _run_cost(u: dict) -> float:
    if not u:
        return 0.0
    return round(sum(u.get(k, 0) / 1e6 * r for k, r in _RATES.items()), 4)


def _confidence(matched: list):
    if not matched:
        return None
    d = matched[0].get("cosine_distance")
    return round(max(0.0, 1.0 - float(d)), 2) if d is not None else None


def _sse(obj: dict) -> str:
    return f"data: {json.dumps(obj)}\n\n"


def _validate_and_save(upload: UploadFile, raw: bytes) -> str:
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "image exceeds 15MB")
    if upload.content_type not in ALLOWED:
        raise HTTPException(415, "image must be JPEG, PNG, or WebP")
    tmp = Path(tempfile.gettempdir()) / f"ecom-{uuid.uuid4().hex}.img"
    tmp.write_bytes(raw)
    try:
        with Image.open(tmp) as im:  # decompression-bomb guard (PIL.MAX_IMAGE_PIXELS) + format check
            im.verify()
    except Exception as exc:  # noqa: BLE001
        tmp.unlink(missing_ok=True)
        raise HTTPException(400, f"invalid image: {exc}") from exc
    return str(tmp)


def _stream(raw_img_path: str, notes: str) -> Iterator[str]:
    graph = _pipeline()
    config = {"configurable": {"thread_id": f"sse-{uuid.uuid4().hex[:10]}"}}
    state: dict = {}
    t0 = time.time()
    yield _sse({"node": "__start__", "status": "running"})
    try:
        for chunk in graph.stream(
            {"raw_img_path": raw_img_path, "merchant_notes": notes},
            config,
            stream_mode="updates",
        ):
            for node, delta in chunk.items():
                state.update(delta)
                dt = round(time.time() - t0, 2)
                if node == "vision":
                    yield _sse({"node": "vision", "status": "ok", "t": dt,
                                "data": {"attributes": delta.get("vision_attributes") or {}}})
                elif node == "pricing":
                    matched = delta.get("similar_catalog_items") or []
                    price = delta.get("pricing_recommendation")
                    yield _sse({"node": "pricing", "status": "warn" if price is None else "ok",
                                "t": dt, "data": {"price": price, "confidence": _confidence(matched),
                                                  "low_confidence": price is None, "comps": matched[:3]}})
                elif node == "compliance":
                    cv = delta.get("compliance_validation") or {}
                    sev = cv.get("max_severity")
                    viols = cv.get("violations_list") or []
                    yield _sse({"node": "compliance",
                                "status": "block" if sev == "BLOCK" else ("warn" if sev else "ok"),
                                "t": dt, "data": {"severity": sev,
                                                  "reason": viols[0]["reason"] if viols else "no violations",
                                                  "violations": viols}})
                elif node == "seo":
                    yield _sse({"node": "seo", "status": "ok", "t": dt,
                                "data": {"listing": delta.get("seo_optimized_listing") or {}}})
        usage = state.get("api_usage") or {}
        if state.get("rejection_reason"):
            yield _sse({"node": "__end__", "status": "rejected",
                        "data": {"cost_usd": 0.0, "rejection_reason": state["rejection_reason"]}})
        else:
            yield _sse({"node": "__end__", "status": "done",
                        "data": {"listing": state.get("seo_optimized_listing"),
                                 "cost_usd": _run_cost(usage),
                                 "cache_read": bool(usage.get("cache_read")), "usage": usage}})
    except Exception as exc:  # noqa: BLE001
        yield _sse({"node": "__end__", "status": "error", "data": {"message": str(exc)}})
    finally:
        Path(raw_img_path).unlink(missing_ok=True)


@app.post("/ingest")
async def ingest(image: UploadFile = File(...), notes: str = Form("")):
    raw = await image.read()
    path = _validate_and_save(image, raw)
    return StreamingResponse(
        _stream(path, notes[:2000]),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/health")
def health():
    return {"status": "ok"}
