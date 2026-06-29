"""Agent B — Vector Pricing (local, free).

Embed the cropped product with OpenCLIP, find the k nearest catalog items in
ChromaDB (cosine), compute a distance-weighted price. Includes a confidence
guard (no real comp -> recommended_price None) and an optional cross-modal
hybrid query (image + attribute text).

The ChromaDB collection + CLIP model are lazily-initialised singletons.
"""

from functools import lru_cache

import chromadb
import numpy as np
from chromadb.utils.data_loaders import ImageLoader
from chromadb.utils.embedding_functions import OpenCLIPEmbeddingFunction
from PIL import Image

from ecom_ingest.config import settings
from ecom_ingest.log import get_logger

log = get_logger(__name__)

_EPS = 1e-5


@lru_cache(maxsize=1)
def get_collection():
    log.info("Connecting ChromaDB at %s (collection=%s)", settings.metadata_db_path,
             settings.chroma_collection)
    client = chromadb.PersistentClient(path=str(settings.metadata_db_path))
    clip = OpenCLIPEmbeddingFunction(
        model_name=settings.clip_model_name,
        checkpoint=settings.clip_checkpoint,
        device=settings.clip_device,
    )
    return client.get_or_create_collection(
        name=settings.chroma_collection,
        embedding_function=clip,
        data_loader=ImageLoader(),
        metadata={"hnsw:space": "cosine"},  # default is L2 — must set cosine
    )


def _weighted_price(pairs: list[tuple[dict, float]]) -> tuple[float, list[dict]]:
    matched, wsum, wtot = [], 0.0, 0.0
    for meta, d in pairs:
        price = float(meta.get("price", 0.0))
        matched.append({"item_id": meta.get("item_id", "?"), "title": meta.get("title", ""),
                        "price": price, "cosine_distance": round(float(d), 4)})
        w = 1.0 / (d + _EPS)
        wsum += price * w
        wtot += w
    return (wsum / wtot if wtot else 0.0), matched


def search_catalog_and_estimate_price(cropped_img_path: str, attr_text: str | None = None,
                                      k: int = 3) -> dict:
    col = get_collection()
    img = np.array(Image.open(cropped_img_path).convert("RGB"))

    res = col.query(query_images=[img], n_results=k, include=["metadatas", "distances"])
    metas = res["metadatas"][0] if res["metadatas"] else []  # nested per-query
    dists = res["distances"][0] if res["distances"] else []
    pairs = list(zip(metas, dists))

    if attr_text:
        tres = col.query(query_texts=[attr_text], n_results=k, include=["metadatas", "distances"])
        tmetas = tres["metadatas"][0] if tres["metadatas"] else []
        tdists = tres["distances"][0] if tres["distances"] else []
        by_id: dict[str, tuple[dict, float]] = {}
        for meta, d in pairs + list(zip(tmetas, tdists)):
            iid = meta.get("item_id", "?")
            if iid not in by_id or d < by_id[iid][1]:
                by_id[iid] = (meta, float(d))
        pairs = sorted(by_id.values(), key=lambda p: p[1])[:k]

    if not pairs:
        return {"recommended_price": None, "low_confidence": True, "matched_catalog_items": []}

    best_distance = min(d for _, d in pairs)
    price, matched = _weighted_price(pairs)

    if best_distance > settings.low_conf_distance:
        return {"recommended_price": None, "low_confidence": True,
                "best_distance": round(float(best_distance), 4), "matched_catalog_items": matched}

    return {"recommended_price": round(price, 2), "low_confidence": False,
            "best_distance": round(float(best_distance), 4), "matched_catalog_items": matched}
