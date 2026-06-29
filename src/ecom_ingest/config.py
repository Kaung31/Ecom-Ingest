"""Central, typed configuration — one source of truth.

Every path, model id, threshold, and security limit lives here. Values can be
overridden via environment variables (matching the field name, case-insensitive)
or the project .env file, so nothing is hardcoded across modules.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict

# src/ecom_ingest/config.py -> project root is two parents up from the package dir
PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Populate os.environ from .env so the Anthropic SDK (which reads ANTHROPIC_API_KEY
# directly from the environment) picks up the key. pydantic-settings reads it too.
load_dotenv(PROJECT_ROOT / ".env")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore")

    # --- paths ---
    project_root: Path = PROJECT_ROOT
    metadata_db_path: Path = PROJECT_ROOT / "metadata_db"
    checkpoint_db: Path = PROJECT_ROOT / "checkpoints.sqlite"
    catalog_csv: Path = PROJECT_ROOT / "data" / "catalog.csv"
    catalog_images_dir: Path = PROJECT_ROOT / "data" / "catalog_images"
    system_prompt_path: Path = PROJECT_ROOT / "prompts" / "system_seo.md"
    # crops go to a private temp dir, never the repo CWD, with a unique name per request
    crop_dir: Path = Path(tempfile.gettempdir()) / "ecom_ingest_crops"

    # --- models ---
    yolo_weights: str = "yolo26s.pt"
    vlm_model: str = "qwen2.5vl:7b"
    seo_model: str = "claude-haiku-4-5"
    clip_model_name: str = "ViT-B-32"
    clip_checkpoint: str = "laion2b_s34b_b79k"
    clip_device: str = "cpu"  # CLIP is small; CPU is the reliable path on macOS
    chroma_collection: str = "store_catalog"

    # --- thresholds ---
    yolo_conf: float = 0.40
    crop_pad_frac: float = 0.05
    low_conf_distance: float = 0.45  # cosine distance above which there is no real comp
    fuzzy_brand_threshold: int = 88

    # --- security limits ---
    max_upload_bytes: int = 15 * 1024 * 1024  # 15 MB upload cap
    max_image_pixels: int = 40_000_000  # decompression-bomb guard for PIL
    seo_max_tokens: int = 1000


settings = Settings()
settings.crop_dir.mkdir(parents=True, exist_ok=True)
