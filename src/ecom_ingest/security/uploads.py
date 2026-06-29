"""Upload validation — size cap, format allow-list, decompression-bomb guard.

Replaces the dashboard's "write any bytes to /tmp with delete=False" path with a
validated, size-bounded write to a private per-request file.
"""

import io
import uuid
from pathlib import Path

from PIL import Image

from ecom_ingest.config import settings

# Guard against decompression bombs: PIL refuses images above this pixel count.
Image.MAX_IMAGE_PIXELS = settings.max_image_pixels

_EXT = {"jpeg": "jpg", "png": "png"}


class UploadError(ValueError):
    """Raised when an uploaded file fails validation."""


def save_validated_image(data: bytes, dest_dir: Path | None = None) -> Path:
    """Validate raw upload bytes and write them to a unique file. Returns the path.

    Checks: size cap, real-image structure (PIL verify), and format allow-list.
    """
    if not data:
        raise UploadError("Empty upload.")
    if len(data) > settings.max_upload_bytes:
        raise UploadError(
            f"File too large: {len(data)} bytes (limit {settings.max_upload_bytes})."
        )
    try:
        # verify() validates structure without decoding the full image; combined
        # with MAX_IMAGE_PIXELS this rejects malformed files and decompression bombs.
        Image.open(io.BytesIO(data)).verify()
        fmt = (Image.open(io.BytesIO(data)).format or "").lower()
    except UploadError:
        raise
    except Exception as e:  # noqa: BLE001 - any PIL failure means an invalid image
        raise UploadError(f"Not a valid image: {e}") from e

    if fmt not in _EXT:
        raise UploadError(f"Unsupported image format: {fmt or 'unknown'} (allowed: jpeg, png).")

    dest_dir = dest_dir or settings.crop_dir
    dest_dir.mkdir(parents=True, exist_ok=True)
    path = dest_dir / f"upload_{uuid.uuid4().hex}.{_EXT[fmt]}"
    path.write_bytes(data)
    return path
