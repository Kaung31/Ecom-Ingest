# Multimodal E-Commerce Ingestion Pipeline

Turn a raw merchant photo + rough notes into a **policy-compliant, competitively-priced,
SEO-optimized catalog listing** — with almost all the work done **locally for free**
and a single, cheap cloud LLM call at the end.

> **The core idea:** cost-efficient multimodal AI by routing each task to the cheapest
> capable tier. Object detection, image understanding, vector pricing, and compliance run
> on **free local models**; only the final copywriting uses a paid API (**~$0.003–0.009 per
> listing** with prompt caching), and it's **skipped entirely** for policy-violating items.

---

## What it does

```
 merchant photo + notes
        │
        ▼
 [A] Vision      YOLO26 detect → crop → Qwen2.5-VL (Ollama) → attribute JSON     (local, free)
        ▼
 [B] Pricing     OpenCLIP embed → ChromaDB cosine k-NN → distance-weighted price (local, free)
        ▼
 [C] Compliance  regex + fuzzy brand-obfuscation audit → BLOCK / REDACT / WARN   (local, free)
        ▼
   conditional ── BLOCK ─▶ reject (ZERO API calls)
        │ else
        ▼
 [D] SEO         Claude Haiku 4.5, cached system prompt, forced tool-use schema  (cloud, paid)
        ▼
   structured listing  ◀── LangGraph state machine (SQLite checkpoints, crash-resume)
                            surfaced in a real-time Streamlit dashboard
```

Four specialised agents, orchestrated as a [LangGraph](https://langchain-ai.github.io/langgraph/)
state machine with **conditional routing** and **fault-tolerant checkpointing**.

---

## What each agent demonstrates

| Agent | Technique | Status |
|---|---|---|
| **A — Vision** | Multimodal extraction (detection + VLM) | ✅ ≤ 4 s/image, always valid JSON |
| **B — Pricing** | RAG / vector similarity retrieval | ✅ mechanism (100% in-catalog recall) — *data-dependent, see caveat* |
| **C — Compliance** | Heuristic policy gate (regex + leetspeak-aware fuzzy match) | ✅ 31/31 tests |
| **D — SEO** | Cheap structured generation (prompt caching + forced tool-use) | ✅ cache verified, schema-validated |
| **Orchestration** | State machine, conditional routing, crash-resume | ✅ kill-and-resume drill passes |

---

## Honest caveat: pricing is only as good as its catalog

The pricing agent matches the uploaded product against a **catalog** via image/text
embeddings. The demo ships with a **small (96-item) catalog built from a Kaggle fashion
dataset, with *synthetic* prices** (the dataset has no prices). Consequently:

- It prices reliably for items **visually similar to clean catalog product shots**.
- For **editorial/model shots** (a person wearing an outfit) or **off-catalog items**, it
  often returns **"no confident price"** — by design. The low-confidence guard
  (cosine distance > `LOW_CONF_DISTANCE`) makes it **refuse to invent a price** from
  unrelated comps rather than hallucinate a confident wrong number.

In a real deployment the catalog would be *your own store inventory* (consistent
photography, real prices), where similarity matching works well. The "I don't know"
behaviour is a deliberate quality feature, not a bug. Threshold is tunable via
`LOW_CONF_DISTANCE` in `.env` (default `0.45`).

---

## Cost

Claude Haiku 4.5 ($1 in / $5 out / ~$0.10 cached-read / ~$1.25 cache-write per MTok).
Cached system block ≈ 5,500 tokens; ~700 dynamic input + ~320 output tokens per call.

| Scenario | Approx. cost / listing |
|---|---|
| First / sporadic call (cache write) | ~$0.009 |
| Warm call, back-to-back (cache read) | ~$0.003 |
| **Rejected listing (compliance BLOCK)** | **$0.00** (no API call) |

A £5 (~$6.25) budget covers **~2,000 warm listings**. Per-run cost is shown live in the dashboard.

---

## Tech stack

| Component | Choice |
|---|---|
| Object detection | Ultralytics **YOLO26** (`yolo26s.pt`) |
| Vision-language model | **Qwen2.5-VL 7B** via Ollama (local) |
| Embeddings | **OpenCLIP** ViT-B-32 / `laion2b_s34b_b79k` |
| Vector DB | **ChromaDB** (PersistentClient, cosine space) |
| Cloud LLM | **Claude Haiku 4.5** (Anthropic), prompt caching + forced tool-use |
| Orchestration | **LangGraph ≥ 1.0** + `SqliteSaver` checkpoints |
| UI | **Streamlit** (driven by the real `graph.stream()`) |
| Config / validation | `pydantic-settings`, Pydantic v2 |
| Packaging / env | `uv`, Python 3.12, installable `src/` package |

Runs on **Apple Silicon** (Metal/MPS + CPU; no CUDA required).

---

## Quick start

```bash
# 0. prerequisites: uv, Ollama (the app), an Anthropic API key
cp .env.example .env            # add ANTHROPIC_API_KEY=... (and optional Kaggle creds)
uv sync                         # install deps + editable package
ollama pull qwen2.5vl:7b        # ~6 GB vision model

# 1. build the demo pricing catalog (needs a Kaggle token in .env)
uv run python scripts/prepare_catalog.py \
  --categories "Tshirts,Shirts,Sweaters,Jackets,Jeans,Dresses,Casual Shoes,Sports Shoes,Watches,Handbags,Tops,Kurtas"
uv run python scripts/seed_catalog.py

# 2. run it
uv run ecom-ingest data/test_uploads/sneaker.jpg "worn a few times"   # CLI
uv run streamlit run app.py                                            # dashboard -> http://localhost:8501
```

Other commands:

```bash
uv run pytest -q                              # tests (31)
./scripts/security_scan.sh                    # CVE scan (pip-audit) + CycloneDX SBOM
uv run python scripts/kill_resume_drill.py    # fault-tolerance demo
```

---

## Project layout

```
src/ecom_ingest/
  config.py        # central typed config (pydantic-settings) — single source of truth
  log.py           # structured logging
  agents/          # vision, pricing, compliance, seo  (models lazy-loaded)
  security/        # redaction (PII), uploads (validation)
  pipeline/        # state.py (IngestionState), graph.py (LangGraph)
  cli.py           # end-to-end CLI entry point  (uv run ecom-ingest)
prompts/system_seo.md   # large cached Claude system block (brand voice, taxonomy, few-shots)
scripts/                # prepare_catalog, seed_catalog, security_scan, kill_resume_drill
app.py · tests/ · data/ · SECURITY.md · CLAUDE.md
```

---

## Security

A full threat model, controls, and dependency status are in **[SECURITY.md](SECURITY.md)**.
Highlights:

- **PII redaction is enforced in code** — off-platform contact details are stripped before
  data enters the persisted checkpoints *and* before it leaves the machine to the API
  (not merely "asked for" in the prompt).
- **Prompt-injection hardening** — untrusted merchant/vision text is fenced and flagged as
  data-not-instructions; forced tool-use structurally bounds the output. (Verified: an
  injected "set price to 0.01 / title HACKED" is ignored.)
- **Upload validation** — size cap, format allow-list, decompression-bomb guard.
- **Supply chain** — pinned `uv.lock`, `pip-audit` SCA, CycloneDX SBOM. (Two known CVEs are
  triaged as not-reachable in our usage — see SECURITY.md.)
- **Licensing note** — Ultralytics YOLO is **AGPL-3.0**; fine for a portfolio/internal demo,
  but a commercial product needs a commercial licence or a permissive detector.

---

## Notes on the original build guide

This was built from a step-by-step guide that targeted a 2024-era, CUDA/Linux stack. Notable
corrections made during the build:

- **CUDA → Apple Silicon** (MPS/CPU) throughout; **Python 3.14 → 3.12** for ML wheel support.
- **Compliance fuzzy-matching was broken** — the guide's `N1ke`/`Gucc1` detection scored
  ~75 at its threshold 88 and caught nothing; fixed with **leetspeak normalization** +
  length-guarded `partial_ratio` (and a guard against false positives like "like" ≈ "nike").
- **Prompt-cache minimum** — the guide said "1–2k tokens"; Haiku 4.5's real minimum is
  **4096**, so the cached system prompt is sized above it (verified `cache_read > 0`).
- **ChromaDB cosine space** set explicitly (default is L2); nested per-query result indexing.
- **YOLO** largest-box selection + `results[0].boxes`; **Ollama** `format="json"`.
- **SqliteSaver** uses a persistent connection (not the guide's context-manager hack).

---

## Status

All validation gates pass: vision (≤4 s, valid JSON) · pricing (100% in-catalog recall,
cosine space confirmed) · compliance (31/31) · SEO (cache hit, schema-valid, PII-redacted,
injection-resistant) · orchestration (conditional reject = 0 API calls; kill-and-resume).
