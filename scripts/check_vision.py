"""Quick validation harness for Agent A (vision).

Runs extract_visual_features over every image in data/test_uploads/, printing the
crop box, timing, and extracted attributes.

Usage: uv run python scripts/check_vision.py
"""

import time

from ecom_ingest.agents.vision import _REQUIRED_KEYS, extract_visual_features
from ecom_ingest.config import settings

TEST_DIR = settings.project_root / "data" / "test_uploads"


def main() -> None:
    images = sorted(p for p in TEST_DIR.glob("*") if p.suffix.lower() in {".jpg", ".jpeg", ".png"})
    if not images:
        print(f"No test images found in {TEST_DIR}")
        return

    for img in images:
        t0 = time.perf_counter()
        result = extract_visual_features(str(img))
        dt = time.perf_counter() - t0

        attrs = result["vision_attributes"]
        schema_ok = all(k in attrs for k in _REQUIRED_KEYS)
        print(f"\n=== {img.name}  ({dt:.2f}s)  schema_ok={schema_ok} ===")
        print(f"  crop: {result['spatial_crop']}")
        for k in _REQUIRED_KEYS:
            print(f"  {k:22s}: {attrs.get(k)!r}")


if __name__ == "__main__":
    main()
