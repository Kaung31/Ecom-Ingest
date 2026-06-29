"""One-time ChromaDB seeding from data/catalog.csv.

ChromaDB embeds each catalog image via the OpenCLIP embedding function
(uris= + ImageLoader). The collection is created with cosine space — ChromaDB's
default is L2, which would corrupt the distance-weighted pricing.

Usage: uv run python scripts/seed_catalog.py
"""

import csv
import sys

import chromadb
from chromadb.utils.data_loaders import ImageLoader
from chromadb.utils.embedding_functions import OpenCLIPEmbeddingFunction

from ecom_ingest.config import settings


def main() -> None:
    if not settings.catalog_csv.exists():
        sys.exit(f"Missing {settings.catalog_csv}. Run scripts/prepare_catalog.py first, "
                 "or provide a CSV with columns: item_id, image_file, price, category, title")

    with open(settings.catalog_csv) as f:
        rows = list(csv.DictReader(f))
    if not rows:
        sys.exit("catalog.csv has no rows.")

    missing = [r["image_file"] for r in rows
               if not (settings.catalog_images_dir / r["image_file"]).exists()]
    if missing:
        sys.exit(f"{len(missing)} image file(s) missing in {settings.catalog_images_dir}, "
                 f"e.g. {missing[:5]}")

    client = chromadb.PersistentClient(path=str(settings.metadata_db_path))
    clip_fn = OpenCLIPEmbeddingFunction(
        model_name=settings.clip_model_name,
        checkpoint=settings.clip_checkpoint,
        device=settings.clip_device,
    )
    col = client.get_or_create_collection(
        name=settings.chroma_collection,
        embedding_function=clip_fn,
        data_loader=ImageLoader(),
        metadata={"hnsw:space": "cosine"},
    )

    col.add(
        ids=[r["item_id"] for r in rows],
        uris=[str(settings.catalog_images_dir / r["image_file"]) for r in rows],
        metadatas=[{"price": float(r["price"]), "item_id": r["item_id"],
                    "category": r["category"], "title": r["title"]} for r in rows],
    )
    print(f"Seeded {col.count()} items into '{settings.chroma_collection}' "
          f"at {settings.metadata_db_path} (cosine space).")


if __name__ == "__main__":
    main()
