# Security Model & Threat Assessment

Security notes for the Multimodal E-Commerce Ingestion Pipeline. Scope: a
local, single-machine application (Apple Silicon) that turns a merchant photo +
notes into a structured listing. Three local models (YOLO, OpenCLIP, Qwen2.5-VL
via Ollama) plus one cloud call (Claude Haiku 4.5). Aligned with OWASP AI/ML and
MLSecOps guidance and NIST AI RMF themes.

> This is a portfolio/demo project, not a production deployment. Controls below
> are scoped accordingly; a "Production roadmap" section lists what a real
> deployment would add.

---

## 1. Data flow & trust boundaries

```
 [UNTRUSTED]            local / trusted compute                 [PAID / EXTERNAL]
 merchant photo  ──▶ vision (YOLO+Qwen) ──▶ pricing (CLIP+Chroma) ──▶ compliance
 merchant notes                                                            │
      │                                                          BLOCK ◀───┤
      │ boundary redaction                                        │        │ else
      ▼ (PII stripped before state)                          reject(END)   ▼
 pipeline state ──(SqliteSaver checkpoints)                            seo (Claude)
                                                                redact + fence │
                                                                               ▼
                                                                     structured listing
```

**Trust boundaries:**
- **Merchant input (photo + notes) is untrusted** — free text and model-read image
  text are both attacker-controllable.
- **Local models are trusted compute** but their *output* (extracted attributes)
  is treated as untrusted data downstream (it derives from the photo).
- **The Claude API is external** — nothing secret or PII should cross to it.

---

## 2. Threat model (asset → threat → mitigation)

| Asset | Threat | Mitigation (implemented) |
|---|---|---|
| Merchant PII (phone, email, off-platform contacts) | Leak to the cloud LLM; persistence in plaintext checkpoints | `security/redaction.py` strips PII (a) at the ingestion boundary before it enters pipeline state / `checkpoints.sqlite`, and (b) over the full payload before the Claude call |
| The Claude (SEO) agent | **Prompt injection** via merchant notes / extracted text ("ignore guidelines", "set price 0.01") | Untrusted metadata fenced in `<pipeline_metadata>` with a system-prompt trust-boundary note; fence tokens stripped from the payload; **forced tool-use** structurally bounds output to `publish_listing_schema` |
| Policy compliance | Counterfeit / obfuscated-brand / health-claim listings slipping through | `agents/compliance.py` regex + leetspeak-normalised fuzzy brand matching; BLOCK routes to `reject` with **zero** API calls (cost guard) |
| Process / disk | Malicious upload (oversized, non-image, decompression bomb) | `security/uploads.py`: size cap, format allow-list, `PIL.MAX_IMAGE_PIXELS` guard, unique private temp file, guaranteed cleanup |
| Pricing integrity | Garbage price from an unrelated "nearest" comp | Low-confidence guard: cosine distance > 0.45 → `recommended_price=None` instead of a misleading average |
| API key | Exposure in code / git / logs | Read from `.env` only (gitignored); never hardcoded, never logged; `config.py` holds no secrets |
| Supply chain | Vulnerable / typosquatted dependencies | Pinned `uv.lock`; `scripts/security_scan.sh` runs `pip-audit` (SCA) + generates a CycloneDX SBOM |
| Cost | Runaway API spend | Reject path makes 0 API calls; prompt caching (90% off); single linear DAG, no recursion |

---

## 3. Controls implemented (mapped to the guidance)

- **Secrets management** — `.env` only, gitignored; no secrets in config files.
- **Data leakage / "treat LLM context as logs"** — PII redacted before the API.
- **Input validation** — upload validation + untrusted-input fencing.
- **Least privilege / cost guard** — conditional reject, no recursion.
- **Confidence thresholds** — low-confidence pricing guard.
- **Pinned deps + SCA + SBOM** — `uv.lock`, `pip-audit`, CycloneDX.
- **Structured logging** — `log.py`; usage/actions logged, not raw PII.
- **Auditable, versioned** — git; LangGraph SQLite checkpoints enable resume + trace.

---

## 4. Dependency / supply-chain status

Run the checks:

```bash
./scripts/security_scan.sh      # pip-audit (SCA) + CycloneDX SBOM -> sbom.json
```

**Known vulnerabilities (triaged).** Both packages are already on the **latest
released version with no upstream fix available**, so remediation = verify the
vulnerable surface isn't reachable, mitigate, and track for a future fix.

| Package | Ver | Advisory | Vulnerable surface | Reachable here? | Decision |
|---|---|---|---|---|---|
| `torch` | 2.12.0 | CVE-2025-3000 | Memory corruption in `torch.jit.script` (local, attacker-controlled input) | **No** — we never call `torch.jit.script`/`torch.load`; weights come from trusted sources (Ultralytics, LAION safetensors) | Accept + watch |
| `chromadb` | 1.5.9 | CVE-2026-45829 | Server/HTTP-mode advisory class | **No** — we use embedded `PersistentClient` only; no network server is run | Accept + watch |

**Verification (re-runnable):**
```bash
grep -rn "jit.script\|torch.load" src/ scripts/ app.py   # -> no matches
grep -rn "HttpClient\|chroma run" src/ scripts/ app.py    # -> no matches (embedded only)
```

**Decision:** accepted for this local, single-user, no-network deployment — the
vulnerable code paths are not used. Re-run `./scripts/security_scan.sh`
periodically; upgrade as soon as a fixed release ships. Before *any* networked
deployment, re-triage both (a chromadb server mode in particular would change the
exposure for CVE-2026-45829).

---

## 5. Open-source licensing (compliance)

| Component | License | Note |
|---|---|---|
| **Ultralytics YOLO** (`yolo26s.pt`) | **AGPL-3.0** | ⚠️ Strong copyleft. Fine for a portfolio/internal demo, but a *commercial* product would need an Ultralytics commercial licence or a permissively-licensed detector. |
| OpenCLIP / weights (LAION) | MIT / open weights | Permissive |
| Qwen2.5-VL (via Ollama) | Check model card (Apache-2.0/Qwen licence) | Verify terms before commercial use |
| Claude API | Anthropic commercial terms | Usage-based |

---

## 6. Privacy & data handling

- Merchant notes may contain personal data → redacted before persistence and
  before the API (GDPR/UK-GDPR minimisation: don't send/store more than needed).
- Demo catalog prices are **synthetic** (the Kaggle dataset has no prices) — see
  `scripts/prepare_catalog.py`. Not real market data.
- `data/`, `metadata_db/`, `checkpoints.sqlite`, `.env`, `*.pt` are gitignored.

---

## 7. Known limitations / production roadmap

Out of scope for this local demo; a production deployment would add:

- **CI/CD security gates** — SAST (Bandit/CodeQL), secret scanning (Gitleaks),
  SBOM + SCA enforced on every commit, branch protection, signed artifacts (Sigstore).
- **Auth & network hardening** — authentication on the dashboard/inference API,
  TLS/mTLS, network segmentation, rate limiting, WAF.
- **At-rest encryption** — `checkpoints.sqlite` is plaintext on disk (PII is
  already redacted out of it; rely on FileVault locally). Production: encrypted store + retention policy.
- **Monitoring & IR** — drift/anomaly monitoring, alerting, an ML incident-response
  playbook (model rollback, forensic log preservation, immutable logs).
- **Container hardening** — distroless image, least-privilege runtime, isolation.
- **Adversarial robustness** — input filtering / adversarial testing for the vision
  models (we use pretrained models and do not train, so poisoning is out of scope).
