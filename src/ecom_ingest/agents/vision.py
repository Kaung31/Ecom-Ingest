"""Agent A — Edge Vision (local, free).

Messy merchant photo -> YOLO detect largest object -> crop -> Qwen2.5-VL (Ollama)
-> structured attribute JSON. Runs locally on Apple Silicon (Metal / CPU).

The YOLO model is a lazily-initialised singleton (loaded once on first use) so
importing this module is cheap and unit-testable.
"""

import base64
import json
import uuid
from functools import lru_cache

import cv2
import ollama
from ultralytics import YOLO

from ecom_ingest.config import settings
from ecom_ingest.devices import torch_device
from ecom_ingest.log import get_logger

log = get_logger(__name__)

_REQUIRED_KEYS = (
    "category", "primary_color", "structural_material",
    "design_pattern", "specific_details", "visible_brand_text",
)

EXTRACTION_PROMPT = """Identify the primary retail product in this image.
Return ONLY a JSON object with exactly these keys:
  "category": one of ["apparel","footwear","electronics","home","accessories","beauty","toys","other"],
  "primary_color": string,
  "structural_material": string,
  "design_pattern": string,
  "specific_details": string (hardware, closures, prints, visible text, condition notes),
  "visible_brand_text": string ("" if none)
No prose, no markdown fences."""


@lru_cache(maxsize=1)
def _get_yolo() -> YOLO:
    log.info("Loading YOLO weights: %s", settings.yolo_weights)
    return YOLO(settings.yolo_weights)


def _fallback_attrs(raw_text: str) -> dict:
    return {"category": "other", "primary_color": "", "structural_material": "",
            "design_pattern": "", "specific_details": (raw_text or "")[:300],
            "visible_brand_text": ""}


def _coerce_schema(attrs: dict) -> dict:
    return {k: (attrs.get(k, "") if attrs.get(k) is not None else "") for k in _REQUIRED_KEYS}


def extract_visual_features(raw_image_path: str, crop_path: str | None = None) -> dict:
    if crop_path is None:
        crop_path = str(settings.crop_dir / f"crop_{uuid.uuid4().hex}.jpg")

    img = cv2.imread(raw_image_path)
    if img is None:
        raise FileNotFoundError(f"Cannot read image: {raw_image_path}")
    h, w = img.shape[:2]

    results = _get_yolo().predict(
        source=raw_image_path, conf=settings.yolo_conf, device=torch_device(), verbose=False
    )
    x1, y1, x2, y2 = 0, 0, w, h  # default: full frame

    boxes = results[0].boxes  # Ultralytics returns a list of Results
    if boxes is not None and len(boxes.xyxy) > 0:
        coords = boxes.xyxy.cpu().numpy()
        areas = (coords[:, 2] - coords[:, 0]) * (coords[:, 3] - coords[:, 1])
        bx = coords[areas.argmax()]  # largest box by area
        pad_x, pad_y = int(settings.crop_pad_frac * w), int(settings.crop_pad_frac * h)
        x1 = max(0, int(bx[0]) - pad_x)
        y1 = max(0, int(bx[1]) - pad_y)
        x2 = min(w, int(bx[2]) + pad_x)
        y2 = min(h, int(bx[3]) + pad_y)

    crop = img[y1:y2, x1:x2]
    cv2.imwrite(crop_path, crop)
    ok, buf = cv2.imencode(".jpg", crop)
    if not ok:
        raise RuntimeError("Failed to JPEG-encode crop")
    b64 = base64.b64encode(buf).decode()

    try:
        resp = ollama.chat(
            model=settings.vlm_model,
            messages=[{"role": "user", "content": EXTRACTION_PROMPT, "images": [b64]}],
            format="json",
            options={"temperature": 0.0},
        )
    except Exception as e:  # noqa: BLE001 - surface a clear, actionable error
        raise RuntimeError(
            f"Ollama VLM call failed ({settings.vlm_model}). Is `ollama serve` running "
            f"and the model pulled? Original error: {e}"
        ) from e

    raw = resp["message"]["content"]
    try:
        attrs = json.loads(raw)
    except json.JSONDecodeError:
        stripped = raw.strip().removeprefix("```json").removesuffix("```").strip()
        attrs = json.loads(stripped) if stripped.startswith("{") else _fallback_attrs(raw)
    if not isinstance(attrs, dict):
        attrs = _fallback_attrs(raw)

    return {
        "spatial_crop": {"x1": x1, "y1": y1, "x2": x2, "y2": y2},
        "cropped_image_path": crop_path,
        "vision_attributes": _coerce_schema(attrs),
    }
