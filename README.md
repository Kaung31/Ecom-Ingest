# Ecom-Ingest

Turns a merchant product photo and a scribbled note into a priced, policy-checked, SEO-ready listing — for about half a cent per item, and $0.00 for anything that gets blocked.

![Python](https://img.shields.io/badge/python-3.12-blue)
![uv](https://img.shields.io/badge/deps-uv-orange)
<!-- TODO: add a license badge once you've picked a license (see LICENSE section below) -->

<!-- TODO: add a screenshot or short GIF here — record the Streamlit flow: upload a photo, watch the four pipeline stages tick through, and show the finished listing with its per-run cost caption -->

## Overview

Listing an item on a resale marketplace means cropping the photo, guessing a fair price, checking it doesn't break platform rules, and writing copy — every time, per item. This pipeline does all four automatically. Three of the four steps (detection, attribute extraction, pricing, compliance) run on free local models; only the final copywriting step calls a paid LLM, and it's skipped entirely if the listing gets blocked.

## Features

- Detects and crops the product in a messy photo, then reads its attributes (color, material, category) with a local vision-language model
- Prices items by finding visually similar catalog items and computing a distance-weighted average, instead of guessing
- Refuses to invent a price when nothing in the catalog is actually similar, rather than returning a misleading number
- Blocks counterfeit, replica, and prohibited-health-claim listings before a single paid API call is made
- Catches obfuscated brand names like "Gucc1" or "N1ke" that plain string matching misses
- Strips phone numbers, emails, and off-platform contact details from seller notes before they're stored or sent anywhere
- Writes the final SEO title, bullets, and marketing copy with a schema-forced Claude call, so the output always validates
- Resumes after a crash without redoing the expensive steps — pipeline state is checkpointed after every stage

## Tech Stack

| Technology | Used for |
|---|---|
| Python 3.12 | Language for the whole pipeline |
| [uv](https://docs.astral.sh/uv/) | Dependency management and packaging |
| [LangGraph](https://langchain-ai.github.io/langgraph/) | Orchestrates the 4 agents as a state machine with checkpointing |
| Ultralytics YOLO26 | Detects and crops the product in the raw photo |
| Ollama + Qwen2.5-VL 7B | Local vision-language model, reads product attributes from the crop |
| OpenCLIP (ViT-B-32) | Embeds images and text into one vector space for similarity search |
| ChromaDB | Vector store holding the catalog embeddings for pricing lookups |
| rapidfuzz | Fuzzy string matching for obfuscated brand names |
| Anthropic Claude Haiku 4.5 | Writes the final listing copy — the only paid step |
| Pydantic v2 / pydantic-settings | Schema validation and typed, env-driven config |
| Streamlit | The dashboard UI |
| FastAPI (optional) | Headless API alternative to the dashboard, streamed over SSE |

## Getting Started

### Prerequisites

- Python 3.12 (managed automatically by `uv` via [.python-version](.python-version))
- [uv](https://docs.astral.sh/uv/getting-started/installation/)
- [Ollama](https://ollama.com), installed and running (`ollama serve`)
- An Anthropic API key ([console.anthropic.com](https://console.anthropic.com))
- Optional: a Kaggle API token, only needed if you want to build the demo pricing catalog

### Installation

```bash
git clone https://github.com/Kaung31/Ecom-Ingest.git
cd Ecom-Ingest
cp .env.example .env
uv sync
ollama pull qwen2.5vl:7b
```

Then open `.env` and set `ANTHROPIC_API_KEY`.

### Build the demo pricing catalog (optional)

Without this, pricing will always return "low confidence" — still correct behavior, just less impressive in a demo.

```bash
uv run python scripts/prepare_catalog.py \
  --categories "Tshirts,Shirts,Sweaters,Jackets,Jeans,Dresses,Casual Shoes,Sports Shoes,Watches,Handbags,Tops,Kurtas"
uv run python scripts/seed_catalog.py
```

### Environment variables

All defaults live in [config.py](src/ecom_ingest/config.py) and can be overridden in `.env`.

| Variable | Required | Default | What it's for |
|---|---|---|---|
| `ANTHROPIC_API_KEY` | Yes | — | Claude API key for the SEO step. Get one at [console.anthropic.com](https://console.anthropic.com) |
| `VLM_MODEL` | No | `qwen2.5vl:7b` | Ollama model tag for vision extraction — use `qwen2.5vl:3b` on low-VRAM machines |
| `SEO_MODEL` | No | `claude-haiku-4-5` | Claude model used for the final listing copy |
| `CLIP_DEVICE` | No | `cpu` | Device for OpenCLIP embeddings (`cpu` or `mps`) |
| `YOLO_CONF` | No | `0.40` | Minimum detection confidence to keep a bounding box |
| `LOW_CONF_DISTANCE` | No | `0.45` | Cosine distance above which pricing refuses to guess |
| `FUZZY_BRAND_THRESHOLD` | No | `88` | rapidfuzz score needed to flag an obfuscated brand name |
| `MAX_UPLOAD_BYTES` | No | `15728640` | Upload size cap (15 MB) |
| `LOG_LEVEL` | No | `INFO` | Python logging level |

### Run it

```bash
uv run streamlit run app.py
```

Open **http://localhost:8501**.

## Usage

**Dashboard:** upload a product photo, type a short note ("slight scratch on sleeve, metallic zippers"), click **Execute Pipeline**. Watch the four stages complete live, then get a title, bullets, marketing copy, and price with a cost caption showing exactly what that run cost.

**CLI**, for scripting or a quick end-to-end check:

```bash
uv run ecom-ingest data/test_uploads/jacket.jpg "slight scratch on sleeve, metallic zippers"
```

Sample output:

```
✓ vision: ['spatial_bbox', 'cropped_img_path', 'vision_attributes']
✓ pricing: ['pricing_recommendation', 'similar_catalog_items']
✓ compliance: ['compliance_validation']
✓ seo: ['seo_optimized_listing', 'api_usage']

--- result ---
Title: Brown Leather Biker Jacket — Quilted Shoulders, Working Metal Zips
Price: £78.0
Rationale: Priced at £78 in line with three comparable catalogued leather jackets (£72–£85), set toward the middle to reflect light wear on the sleeve.
API usage: {'in': 712, 'out': 318, 'cache_read': 5510, 'cache_write': 0}
```

**A blocked item costs nothing.** Notes like `"N1ke Air Max, 1:1 quality, barely worn"` get caught by the compliance agent (obfuscated brand + counterfeit language) and rejected before the Claude call ever fires — `api_usage` never appears.

## Project Structure

```
Ecom-Ingest/
├── app.py                  # Streamlit dashboard — the main UI
├── prompts/
│   └── system_seo.md        # cached system prompt for the SEO agent
├── src/ecom_ingest/
│   ├── agents/                # vision, pricing, compliance, seo — the 4 pipeline stages
│   ├── security/                # upload validation + PII redaction
│   ├── pipeline/                  # LangGraph state schema + graph definition
│   ├── config.py                   # every tunable value, overridable via env vars
│   └── cli.py                       # `ecom-ingest` command-line entry point
├── scripts/                  # one-off tools: seed the catalog, crash-resume drill, security scan
├── server/                   # optional FastAPI + SSE server, alternative to the Streamlit UI
├── deploy/                    # Modal deployment config for the SSE server
├── tests/                     # pytest suite (compliance agent only — see Known Limitations)
└── pyproject.toml               # dependencies + the `ecom-ingest` script entry point
```

## How It Works

A photo and a note go into a [LangGraph](https://langchain-ai.github.io/langgraph/) state machine with four stages: **vision** (YOLO26 crops the product, a local VLM reads its attributes), **pricing** (OpenCLIP + ChromaDB find similar catalog items and compute a weighted price), **compliance** (regex + fuzzy matching audit the text for policy violations), and **SEO** (Claude writes the final copy). After compliance, the graph branches: a `BLOCK`-severity violation routes straight to a reject node and the run ends there — the SEO node, and its API call, are never reached. State is checkpointed to SQLite after every stage, so a crash before the SEO call doesn't force a redo of the vision/pricing/compliance work on resume.

```
photo + notes → vision → pricing → compliance ─┬─ BLOCK → reject (no API call)
                                                └─ else  → SEO (Claude) → listing
```

## Roadmap / Known Limitations

- Only the compliance agent has automated tests (31 tests in [tests/test_compliance.py](tests/test_compliance.py)). Vision, pricing, SEO, and the graph itself depend on a local model daemon, a seeded vector DB, or a billed API key, and aren't mocked yet.
- No authentication on the Streamlit dashboard or the optional FastAPI endpoint — fine for local use, not for exposing beyond localhost.
- The demo pricing catalog uses synthetic prices (the source dataset has no real ones) — good for proving the mechanism, not for real market pricing.
- The FastAPI SSE server runs the pipeline synchronously inside an async handler, so one slow request can hold up others under real concurrent load.
- No Dockerfile or CI pipeline for the main app yet — only the optional Modal deployment for the SSE variant.

## License

<!-- TODO: no LICENSE file exists yet. If this is a public portfolio project, MIT is the standard default — add a LICENSE file and update this section. -->

## Contact

- **Name:** TODO
- **GitHub:** [Kaung31](https://github.com/Kaung31)
- **LinkedIn:** TODO
