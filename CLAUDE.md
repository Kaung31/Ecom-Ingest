# CLAUDE.md — Project Instructions for Claude Cowork / Claude Code

> Place this file in the root of the `ecom-ingest` project folder. It gives the agent
> full context on the architecture, conventions, known pitfalls, and current task list
> so it can build, debug, and extend the pipeline without re-explaining anything.

---

## Project Overview

**Name:** Multimodal E-Commerce Inventory Intelligence & Visual Discovery Pipeline

**Goal:** Convert a raw merchant product photo + unstructured notes into a policy-compliant,
competitively priced, SEO-optimized catalog listing. All heavy processing (vision, embeddings,
vector search, compliance) runs **locally for free**; the only paid step is one Claude API call
for final copy (~$0.006 per listing with prompt caching).

**Pipeline flow (4 agents, orchestrated by LangGraph):**

```
photo + notes
  → [vision]     YOLO26 detect/crop → Qwen2.5-VL via Ollama → attribute JSON   (local)
  → [pricing]    OpenCLIP ViT-B-32 embed → ChromaDB k-NN (cosine) → weighted price (local)
  → [compliance] regex + rapidfuzz heuristic audit → BLOCK / REDACT / WARN     (local)
  → conditional: BLOCK → reject node (NO API call) | else → [seo]
  → [seo]        Claude Haiku 4.5, cached system prompt, forced tool-use JSON  (paid)
```

State is checkpointed to `checkpoints.sqlite` via LangGraph `SqliteSaver` so a failed run
resumes after the last successful node.

---

## Tech Stack (pinned decisions — do not substitute without asking)

| Component | Choice | Notes |
|---|---|---|
| Python | 3.12 | managed with `uv` |
| Object detection | Ultralytics **YOLO26** (`yolo26s.pt`) | NOT YOLOv8 — the blueprint is outdated |
| Local VLM | **`qwen2.5vl:7b`** via Ollama | official tag; use `:3b` if VRAM-constrained |
| Embeddings | OpenCLIP `ViT-B-32` / `laion2b_s34b_b79k` | shared image+text vector space, 512-dim |
| Vector DB | ChromaDB (PersistentClient, `./metadata_db`) | collection `store_catalog` |
| LLM API | **`claude-haiku-4-5`** (Anthropic) | verify current model ID at docs.claude.com before pinning |
| Orchestration | LangGraph ≥ 1.0 + `langgraph-checkpoint-sqlite` | `SqliteSaver`, never `InMemorySaver` |
| UI | Streamlit | driven by `graph.stream()`, never mocked |
| Schema/validation | Pydantic v2 | `SEOListingOutput` is the source of truth |
| Testing | pytest | fixtures in `tests/fixtures/` |

---

## Repository Layout

Installable `src/` package (`ecom_ingest`); run via `uv run`. No `sys.path` hacks.

```
ecom-ingest/
├── CLAUDE.md                  # this file
├── .env                       # ANTHROPIC_API_KEY (never commit; never print)
├── .env.example               # template (committed)
├── pyproject.toml             # packaged (hatchling, src layout); [project.scripts] ecom-ingest
├── src/ecom_ingest/
│   ├── config.py              # central typed config (pydantic-settings) — one source of truth
│   ├── log.py                 # structured logging
│   ├── devices.py             # torch device (mps/cpu — no CUDA on Apple Silicon)
│   ├── agents/
│   │   ├── vision.py          # Agent A: YOLO + Qwen2.5-VL (lazy model load)
│   │   ├── pricing.py         # Agent B: OpenCLIP + ChromaDB + weighted price (lazy)
│   │   ├── compliance.py      # Agent C: regex + rapidfuzz audit
│   │   └── seo.py             # Agent D: Claude call (prompt caching + tool_choice, lazy)
│   ├── security/
│   │   ├── redaction.py       # enforces REDACT: strips PII before persist + before API
│   │   └── uploads.py         # upload validation: size cap, format, decompression-bomb guard
│   ├── pipeline/
│   │   ├── state.py           # IngestionState (source of truth)
│   │   └── graph.py           # LangGraph StateGraph, conditional routing, SqliteSaver
│   └── cli.py                 # end-to-end CLI harness (boundary redaction + error handling)
├── prompts/system_seo.md      # cached Claude system block (brand voice, taxonomy, few-shots)
├── scripts/
│   ├── prepare_catalog.py     # download/prep Kaggle fashion dataset -> data/catalog.csv
│   └── seed_catalog.py        # one-time ChromaDB seeding from data/catalog.csv
├── data/{catalog_images,test_uploads}/
├── tests/
└── app.py                     # Streamlit dashboard (validated uploads, boundary redaction)
```

**Security model (added in the hardening pass):**
- `security/redaction.py` *enforces* the REDACT severity: PII / off-platform contact
  details are stripped (a) at the ingestion boundary so raw PII never enters pipeline
  state or `checkpoints.sqlite`, and (b) defensively over the context sent to Claude.
- `security/uploads.py` validates every upload (size cap, format allow-list, PIL
  decompression-bomb guard) and writes to a unique private temp file.
- Crops use a unique per-request path under a temp dir (never the repo CWD).
- All tunables (paths, model ids, thresholds, limits) live in `config.py`; override via env / `.env`.

---

## Hard Rules / Known Pitfalls (violating these caused real bugs)

1. **ChromaDB distance:** ALWAYS create the collection with
   `metadata={"hnsw:space": "cosine"}`. Default is L2, which silently corrupts the
   distance-weighted pricing formula. The space cannot be changed after creation —
   delete `./metadata_db` and reseed if wrong.
2. **ChromaDB query results are nested per-query:** use
   `res["metadatas"][0][i]` and `res["distances"][0][i]`.
3. **Ultralytics results are a list:** `results[0].boxes`, never `results.boxes`.
   Select the **largest-area** box, not the first one; pad the crop ~5% each side;
   fall back to full frame if no detection ≥ conf 0.40.
4. **Ollama JSON:** pass `format="json"` and `temperature 0`; still validate keys and
   default missing ones — JSON mode guarantees syntax, not schema.
5. **Prompt caching:** `prompts/system_seo.md` must stay byte-identical between calls
   and large enough to exceed the model's minimum cacheable prefix, or
   `cache_control` silently does nothing. Log `response.usage` on every call and
   assert `cache_read_input_tokens > 0` from the second call onward.
6. **Forced structured output:** Agent D uses
   `tool_choice={"type": "tool", "name": "publish_listing_schema"}` with the tool's
   `input_schema` generated from `SEOListingOutput.model_json_schema()`.
   Validate every response with `SEOListingOutput(**block.input)`.
7. **Cost guard:** the `reject` path must make ZERO Anthropic API calls.
8. **Model loading:** YOLO, OpenCLIP, ChromaDB client, and Anthropic client are
   module-level singletons. In Streamlit, the compiled graph lives behind
   `@st.cache_resource`. Never reload models per request.
9. **VRAM (8 GB cards):** run OpenCLIP on CPU, consider `qwen2.5vl:3b`, and set a low
   `OLLAMA_KEEP_ALIVE` if CUDA OOM appears.
10. **Secrets:** read `ANTHROPIC_API_KEY` from `.env` only. Never echo it, never
    hardcode it, never commit `.env`.

---

## Conventions

- Type hints everywhere; functions return plain dicts matching the LangGraph state keys.
- Node functions return ONLY the keys they update (LangGraph merges them into state).
- Currency is GBP in user-facing output; API cost accounting is USD.
- Compliance severities: `BLOCK` > `REDACT` > `WARN`. `is_compliant` is False only on BLOCK.
- Low-confidence pricing: if best cosine distance > 0.45, return
  `recommended_price: None` + `"low_confidence": true` instead of a misleading average.
- Tests: every bug fixed gets a regression test in `tests/`.

---

## LangGraph State Schema (source of truth)

```python
class IngestionState(TypedDict):
    raw_img_path: str
    merchant_notes: str
    cropped_img_path: Optional[str]
    spatial_bbox: Optional[dict]
    vision_attributes: Optional[dict]
    pricing_recommendation: Optional[float]
    similar_catalog_items: Optional[list]
    compliance_validation: Optional[dict]
    seo_optimized_listing: Optional[dict]
    api_usage: Optional[dict]
    rejection_reason: Optional[str]
```

Edges: `START → vision → pricing → compliance →(conditional)→ seo|reject → END`.

---

## Task Roadmap (work top-down; check off as completed)

- [ ] **Phase 0:** env setup — uv project, deps, `ollama pull qwen2.5vl:7b`, GPU smoke test
- [ ] **Phase 1:** `agents/vision.py` — gate: 8/10 messy photos correctly cropped+tagged ≤ 4 s
- [ ] **Phase 2:** `scripts/seed_catalog.py` (≥ 50 items, ≥ 5 categories) + `agents/pricing.py`
      — gate: top-3 recall ≥ 80% on re-photographed known items
- [ ] **Phase 3:** `agents/compliance.py` + 20-string pytest fixture set — gate: all fixtures pass
- [ ] **Phase 4:** `prompts/system_seo.md` + `agents/seo.py` — gate: cache reads non-zero on
      call ≥ 2; output always validates against `SEOListingOutput`
- [ ] **Phase 5:** `pipeline/graph.py` + `run_once.py` — gate: clean item completes end-to-end;
      counterfeit-worded item routes to reject with zero API calls
- [ ] **Phase 6:** kill-and-resume drill — gate: same `thread_id` + `graph.invoke(None, config)`
      resumes at `seo` without re-running local nodes
- [ ] **Phase 7:** `app.py` Streamlit dashboard with real `graph.stream()` log, comps expander,
      and per-run cost caption
- [ ] **Phase 8:** pytest suite green, README with architecture diagram + cost table, demo video

---

## How to Run

```bash
uv sync                                   # install deps + editable package
ollama serve                              # if not already running as a service
uv run python scripts/prepare_catalog.py  # one-time: build demo catalog (needs Kaggle token)
uv run python scripts/seed_catalog.py     # one-time: seed ChromaDB
uv run ecom-ingest                        # CLI end-to-end test (or: uv run python -m ecom_ingest.cli)
uv run streamlit run app.py               # dashboard
uv run pytest -q                          # tests
```

## When Unsure

- Anthropic API details (model IDs, caching rules, tool use): check https://docs.claude.com — do not rely on memory.
- Ultralytics/YOLO26 API: https://docs.ultralytics.com/models/yolo26/
- ChromaDB API: https://docs.trychroma.com/
- LangGraph persistence/checkpointers: https://docs.langchain.com/oss/python/langgraph/persistence
- Ask the user before: adding new paid services, changing pinned models, or restructuring the state schema.
