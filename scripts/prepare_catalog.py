"""Build a demo catalog from the Kaggle fashion-product-images dataset.

Downloads `paramaggarwal/fashion-product-images-small`, samples a spread of items
across visually distinct categories, copies their images into
data/catalog_images/, and writes data/catalog.csv.

IMPORTANT — synthetic prices: this dataset ships category metadata but no prices.
We synthesize a plausible GBP price per article type (deterministic, seeded by
item id) so Agent B has something to weight against. This is fine for a portfolio
demo; just be honest that the prices are generated, not real market data.

Prerequisites:
  - Kaggle API token at ~/.kaggle/kaggle.json (chmod 600), or KAGGLE_USERNAME /
    KAGGLE_KEY env vars. Get it from https://www.kaggle.com/settings -> API.

Usage:
  uv run python scripts/prepare_catalog.py --n-per-category 8 --max-categories 8
"""

import argparse
import csv
import random
import shutil
import sys
from pathlib import Path

from ecom_ingest.config import settings

DATA = settings.project_root / "data"
IMAGES_OUT = settings.catalog_images_dir
CSV_OUT = settings.catalog_csv
DATASET = "paramaggarwal/fashion-product-images-small"

# Base GBP price by articleType; fallback by masterCategory; final fallback flat.
_PRICE_BY_ARTICLE = {
    "Tshirts": 15, "Shirts": 28, "Casual Shoes": 45, "Sports Shoes": 60,
    "Formal Shoes": 70, "Heels": 50, "Sandals": 25, "Watches": 120, "Handbags": 65,
    "Sunglasses": 40, "Wallets": 30, "Belts": 22, "Backpacks": 38, "Jackets": 80,
    "Sweaters": 45, "Jeans": 50, "Trousers": 40, "Dresses": 55, "Kurtas": 30,
    "Tops": 20, "Caps": 18, "Socks": 8, "Flip Flops": 12, "Perfume and Body Mist": 35,
}
_PRICE_BY_MASTER = {"Apparel": 35, "Footwear": 45, "Accessories": 40,
                    "Personal Care": 25, "Free Items": 10}


def _price_for(article_type: str, master: str, item_id: str) -> float:
    base = _PRICE_BY_ARTICLE.get(article_type) or _PRICE_BY_MASTER.get(master, 30)
    rng = random.Random(item_id)            # deterministic per item
    factor = rng.uniform(0.8, 1.25)          # +/- variation around the base
    return round(base * factor, 2)


def _download() -> Path:
    try:
        from kaggle.api.kaggle_api_extended import KaggleApi
    except OSError as e:
        sys.exit(f"Kaggle auth failed: {e}\nPut a token at ~/.kaggle/kaggle.json (chmod 600).")
    api = KaggleApi()
    api.authenticate()
    dest = DATA / "_kaggle_fashion"
    dest.mkdir(parents=True, exist_ok=True)
    if not (dest / "styles.csv").exists():
        print(f"Downloading {DATASET} (~600 MB) ...")
        api.dataset_download_files(DATASET, path=str(dest), unzip=True)
    return dest


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n-per-category", type=int, default=8)
    ap.add_argument("--max-categories", type=int, default=8)
    ap.add_argument("--categories", type=str, default="",
                    help="Comma-separated article types to include explicitly "
                         "(overrides --max-categories). e.g. 'Sweaters,Jackets,Jeans'")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    src = _download()
    images_dir = next((p for p in [src / "images", src / "fashion-dataset" / "images"]
                       if p.exists()), None)
    styles_csv = next((p for p in [src / "styles.csv", src / "fashion-dataset" / "styles.csv"]
                       if p.exists()), None)
    if not images_dir or not styles_csv:
        sys.exit(f"Could not locate images/ and styles.csv under {src}")

    # styles.csv has ragged rows (productDisplayName can contain commas) -> tolerant read.
    with open(styles_csv, encoding="utf-8") as f:
        reader = csv.reader(f)
        header = next(reader)
        idx = {name: i for i, name in enumerate(header)}
        rows = []
        for parts in reader:
            if len(parts) < len(header):
                continue
            rows.append(parts)

    # group by articleType, keep only items whose image actually exists
    by_type: dict[str, list[dict]] = {}
    for parts in rows:
        item_id = parts[idx["id"]]
        img = images_dir / f"{item_id}.jpg"
        if not img.exists():
            continue
        atype = parts[idx["articleType"]]
        by_type.setdefault(atype, []).append({
            "id": item_id,
            "articleType": atype,
            "masterCategory": parts[idx["masterCategory"]],
            "name": parts[idx["productDisplayName"]] if idx.get("productDisplayName") else atype,
            "img": img,
        })

    rng = random.Random(args.seed)
    if args.categories.strip():
        requested = [c.strip() for c in args.categories.split(",") if c.strip()]
        chosen_types = [c for c in requested if c in by_type]
        missing = [c for c in requested if c not in by_type]
        if missing:
            print(f"WARNING: requested categories not in dataset, skipping: {missing}")
    else:
        chosen_types = sorted(by_type, key=lambda t: len(by_type[t]), reverse=True)[: args.max_categories]

    IMAGES_OUT.mkdir(parents=True, exist_ok=True)
    out_rows = []
    for atype in chosen_types:
        items = by_type[atype]
        rng.shuffle(items)
        for it in items[: args.n_per_category]:
            fname = f"{it['id']}.jpg"
            shutil.copy(it["img"], IMAGES_OUT / fname)
            out_rows.append({
                "item_id": it["id"],
                "image_file": fname,
                "price": _price_for(it["articleType"], it["masterCategory"], it["id"]),
                "category": it["articleType"],
                "title": it["name"],
            })

    with open(CSV_OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["item_id", "image_file", "price", "category", "title"])
        w.writeheader()
        w.writerows(out_rows)

    print(f"Wrote {len(out_rows)} items across {len(chosen_types)} categories to {CSV_OUT}")
    print(f"Categories: {chosen_types}")


if __name__ == "__main__":
    main()
