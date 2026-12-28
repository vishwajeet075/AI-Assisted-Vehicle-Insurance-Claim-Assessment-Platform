# Low-Level Design (LLD) — Claimwise Vehicle Insurance Claim Assessment Platform

## 1. Repository & Module Layout

| Path | Role |
|---|---|
| `backend/app/main.py` | FastAPI factory (`create_app`), wires OpenAI-compatible adapters, `HttpInsurerPolicyVerifier`, `RepairCostCatalogLoader`, MySQL LangGraph checkpointer, and `AgentExecutionAuditWriter`. |
| `backend/app/core/config.py` | Pydantic `Settings` (`APP_*` prefix): DB URL, JWT config, `insurer_api_base_url`, `strict_policy_verification`, per-agent model defaults (`gemini-2.5-flash`, `gemini-2.5-flash-lite`, `qwen.qwen3-vl-235b-a22b`, `claude-sonnet-5`). |
| `backend/app/db/models.py` | 15 SQLAlchemy ORM models on MySQL 8 (`InnoDB`, `utf8mb4`). |
| `backend/app/evidence/forensics.py`, `perceptual.py`, `storage.py`, `validation.py` | SHA-256 hashing, 64-bit `dHash` computation, Pillow EXIF & `pypdfium2`/raw PDF metadata & C2PA tamper extraction, live-camera token verification. |
| `backend/app/integrations/insurers.py` | Async HTTP client (`HttpInsurerPolicyVerifier`) authenticating via `X-Insurer-Key` against `:8010`. |
| `backend/app/workflow/state.py` | `ClaimState` TypedDict (`state_schema_version = 5`), reducer annotations (`operator.add`), and typed sub-results. |
| `backend/app/workflow/graph.py` | `build_claim_graph` (`graph_version = "demo-v2"`): all graph nodes, conditional edges, consistency reconciliation, scoring, blocking gates, HITL interrupt, and IMT-23 settlement math. |
| `backend/app/workflow/policy_rag.py` | Hybrid Dense-Vector + BM25 + Rule-Boosted RRF RAG over 18 IMT & endorsement clauses (`IMT-15/21/22/23/24/28/29`, `ADDON-NILDEP/CONS/ENG/RTI/RSA/KEY`, `SEC-III-TPO`, `GEN-COND-1/3/4/8`). |
| `backend/app/workflow/prompt_safety.py` | Untrusted XML data sandboxing (`<untrusted_data>`) & adversarial prompt-injection detector (`instruction_override_directive`, `forced_approval_or_score_directive`, etc.). |
| `backend/evals/run_eval.py` | Automated Golden Evaluation Harness (`golden_cases.json`) scoring routing accuracy, approval-blocking gates, RAG clauses, and IMT-23 settlement math. |
| `backend/app/workflow/garage_registry.py` | Empaneled partner verification (`GAR-HYN-NSK-01`, `GAR-HYN-MUM-02`, `GAR-MSZ-PUN-03`, `GAR-TAT-PUN-04`) + GSTIN regex check. |
| `backend/app/workflow/openai_fraud.py` & `openai_investigator.py` | Behavioral anomaly scorer & conditional ReAct agent (`claim_investigator`) with automatic JSON schema self-repair turns on malformed LLM output. |
| `backend/app/workflow/copilot.py` | `OpenAICompatibleCaseCopilot`, DB state reconstructor (`reconstruct_claim_state_from_run`), `_parse_copilot_output`, and `calculate_provisional_settlement`. |
| `backend/app/workflow/settlement_pdf.py` | Pure-Python PDF renderer for `/claims/{claim_id}/settlement/advice.pdf`. |
| `backend/app/api/*.py` | REST routers: `auth.py`, `policies.py`, `claims.py`, `evidence.py`, `analytics.py`, `health.py`. |
| `insurer-service/` | Standalone Insurer Verification Gateway (`app.py`, `db.py`, `schemas.py`, `export_sample_pdfs.py`). |
| `frontend/src/app/` | Angular 20 standalone components, JWT interceptor, route guards (`guestGuard`, `authGuard`, `customerGuard`, `staffGuard`), API service, and TypeScript contracts (`core/models.ts`). |

---

## 2. Database Schema

### 2.1 Core Application MySQL Tables (`backend/app/db/models.py`)

| Table | Key Columns & Purpose |
|---|---|
| `users` | `id`, `email` (unique), `password_hash`, `role` (`customer`, `claims_officer`, `fraud_investigator`, `admin`), `is_active`. |
| `policies` | `id`, `customer_id` (FK `users`), `policy_number` (unique), `vehicle_registration`, `vehicle_make`, `vehicle_model`, `vehicle_year`, `status`, `coverage_type`, `start_date`, `end_date`, `coverage_limit`, `deductible`, `zero_dep`, `insured_declared_value`, `ncb_percentage`, `extras_json`, `source_document_id`, `verification_status`. |
| `policy_documents` | Uploaded policy PDF metadata, `sha256`, `object_key`, `extraction_status`, `extraction_method`, `extracted_json`. |
| `claims` | `id`, `customer_id`, `policy_id`, `claim_number` (unique), `status` (`draft`, `submitted`, `processing`, `under_review`, `needs_input`, `approved`, `rejected`, `fraud_confirmed`), `incident_at`, `description`, `reported_repair_amount`. |
| `claim_images` | `claim_id`, `object_key`, `mime_type`, `sha256`, `perceptual_hash` (`String(16)`), `forensics_metadata` (`JSON`), `quality_status`. |
| `claim_documents` | `claim_id`, `object_key`, `document_type` (`garage_estimate`, etc.), `sha256`, `forensics_metadata` (`JSON`), `parse_status`. |
| `claim_history` | Seeded/historical loss records (`customer_id`, `mock_reference`, `claim_date`, `claim_type`, `reported_amount`, `outcome`). |
| `workflow_runs` | `run_id` (UUID), `claim_id`, `thread_id` (unique), `graph_version`, `state_schema_version`, `status`, `route`, `fraud_score`, `recommended_payout`, `route_reasons`, `assessment_summary` (`JSON`). |
| `agent_execution_logs` | Per-node telemetry: `workflow_run_id`, `node_name`, `agent_name`, `model_name`, `status`, `attempt_number`, `latency_ms`, `error_code`, `retryable`. |
| `estimate_extractions` & `estimate_extraction_items` | Persisted garage quote header (`garage_name`, `reported_total`, `extracted_total`, `confidence`) and normalized line items (`line_number`, `description`, `category`, `normalized_part_key`, `quantity`, `unit_amount`, `line_total`). |
| `estimate_validations` | Persisted market range (`expected_min_amount`, `expected_max_amount`, `reported_amount`, `variance_score`, `repair_cost_version`, `market_range_position`, `market_evidence_coverage`, `market_cost_breakdown`, `market_sources`). |
| `fraud_assessments` | `workflow_run_id`, `status`, `score`, `category`, `feature_scores` (`JSON`), `anomaly_indicators` (`JSON`), `summary`. |
| `settlement_results` | `workflow_run_id`, `expected_cost`, `reported_amount`, `approved_amount`, `coverage_limit`, `deductible`, `recommended_payout`, `rule_version`. |
| `claim_reviews` | Append-only HITL decisions (`workflow_run_id`, `reviewer_id`, `reviewer_role`, `evidence_snapshot`, `review_sequence`, `recommended_route`, `decision`, `comment`). |
| `claim_timeline_events` | Deduplicated (`event_key` unique) customer/staff journey milestones (`claim_id`, `workflow_run_id`, `event_type`). |
| `vehicle_catalog`, `repair_taxonomy`, `catalog_price_entries`, `repair_price_references` | Normalized Repair KB `repair-kb-2026-12-v3` storing vehicle classes, part material types (`plastic_nylon_rubber`, `electrical`, `glass`, `metal`), `default_depreciation_pct`, `is_consumable`, GST rate, and region min/max price ranges. |

### 2.2 Insurer Registry SQLite (`insurer-service/db.py`)

- `insurer_policies`: Holds `policy_number`, `insurer_code`, `insurer_name`, `insured_name`, `vehicle_*`, `status`, `premium_status`, `coverage_type`, `start_date`, `end_date`, `cancelled_at`, `coverage_limit`, `deductible`, `zero_depreciation`, `insured_declared_value`, `add_ons_json`, `total_loss_settled`, `prior_insurer_claims`.

---

## 3. LangGraph State & Execution Graph (`state.py` & `graph.py`)

### 3.1 `ClaimState` Contract (`state_schema_version = 5`)

- **Immutable Submission Fields:** `claim_id`, `customer_id`, `workflow_run_id`, `thread_id`, `graph_version` (`demo-v2`), `state_schema_version`, `policy_number`, `vehicle_make/model/year/registration`, `incident_at`, `description`, `evidence_refs`, `reported_repair_amount`.
- **Stage Outputs:** `intake_result`, `policy_result`, `damage_result`, `estimate_extraction`, `market_estimate`, `claim_history`, `estimate_validation`, `fraud_analysis`, `fraud_result`, `investigation_result`, `settlement_result`.
- **Governance & Reducers:** `workflow_status`, `route`, `route_reasons`, `review_request`, `review_decision`, plus list-append reducers (`Annotated[list[...], operator.add]`) for `review_decisions`, `errors`, and `warnings`.

### 3.2 Directed Graph Topology (`build_claim_graph`)

```text
START -> validate_submission
  ├─[workflow_status == "review_required"]──────────────────────────▶ human_review
  └─[continue]──▶ dispatch_parallel
                    ├─▶ claim_intake ──▶ damage_assessment ──┐
                    ├─▶ policy_verification ─────────────────┼─▶ market_repair_estimation ─▶ estimate_validation
                    ├─▶ estimate_extraction ─────────────────┘                                   │
                    └─▶ claim_history ───────────────────────────────────────────────────────────▼
                                                                                          fraud_analysis
                                                                                                 │
                                                                                          fraud_scoring
                                            ┌─[investigation_triggers == True]──▶ claim_investigator ─┐
                                            └─[False]──────────────────────────────────────────────────▼
                                                                                                  route_claim
                                            ┌─[route == "auto_approve"]───────────────────▶ settlement_calculation ─▶ END
                                            └─[manual_review / fraud_investigation]───────▶ human_review
                                                                                               │ (interrupt)
                                                                                               ▼
                                                                                      apply_review_decision
                                              ├─[workflow_status == "running" (approve)]──▶ settlement_calculation ─▶ END
                                              ├─[refer_fraud / not_fraud / blocked]──────▶ human_review
                                              └─[needs_input / closed / fraud_confirmed]─▶ END
```

---

## 4. Deterministic Engines & Decision Math

### 4.1 Forensics & Evidence Reconciliation (`forensics.py` & `graph.py`)

- **Photo Forensics:** Extracts EXIF `Make`, `Model`, `LensModel`, `MakerNote`, `Software`, `DateTimeOriginal`, GPS tags, and C2PA JUMBF AI provenance markers. Live camera captures carry an internal camera provenance token (`capture_source = "live_camera"` / `has_live_or_hardware_provenance = True`); gallery uploads lacking MakerNote/hardware optics set `unverified_gallery_upload = True`.
- **PDF Forensics:** Extracts `/Creator`, `/Producer`, `/CreationDate`, `/ModDate`. Editing tools (`Canva`, `Photoshop`, etc.) or `CreationDate < incident_at` / `ModDate > CreationDate` raise `pdf_tamper_detected`.
- **Perceptual Similarity:** 64-bit `dHash` Hamming distance against prior claim photos flags cross-claim / cross-account visual duplicates (`perceptually_similar_evidence`).
- **Centralized Evidence Consistency Engine (`_reconcile_evidence_consistency`):** Reconciles Vision `photo_authenticity`, metadata provenance, `dHash` / SHA-256 duplicates, and plate/class/document vehicle identity. Assigns `overall_authenticity` (`blocked_synthetic_or_duplicate`, `suspicious_requires_verification`, `unverified_gallery_provenance`, or `verified_authentic`), preventing contradictory claims that an AI-flagged or duplicate photo is authentic merely because pixels look photorealistic.

### 4.2 Estimate Validation, Risk Scoring & Approval Blocking

- **Pricing & Variance:** Computes `variance_score` (percentage outside `[expected_min, expected_max]`, `0.0` when `within`) and `midpoint_deviation_pct` (`(reported - midpoint) / midpoint * 100`). Checks GST `<= 28%` (`tax_validation`), Constructive Total Loss (`reported >= 0.75 * IDV`), and empaneled garage network (`verify_garage_provenance`).
- **Fraud Scoring (`fraud_scoring`):**
  - Computes weighted `base_score` from claim frequency, anomaly indicators, severity, and prior confirmed fraud.
  - Computes corroborated `risk_floor`:
    - `0` when no active anomaly/forensic signals exist.
    - `45–65` (`45 + 5 * (medium_count - 1)`) for single medium anomalies (document vehicle conflict, same-date claim, repeat parts, excessive tax, EXIF/PDF tamper, missing hardware EXIF).
    - `71` when 2 corroborated high signals occur OR vehicle identity mismatch (`plate` / `class`) triggers.
    - `80–98` (`80 + 3 * extra_signals + (3 if critical >= 2 else 0)`) when 3+ signals or `plate + class` conflicts fire.
  - Final `score = max(base_score, risk_floor)`; categories: `< 30` (`low`), `30–70` (`medium`), `> 70` (`high`). Prompt-injection attempts detected in `<untrusted_data>` inputs trigger `prompt_injection_attempt` and high risk-floor escalation.
- **Approval Eligibility (`_compute_approval_eligibility`):** Blocks `approve` (`status = "blocked"`) on unresolved AI/synthetic provenance, cross-claim hash/dHash reuse, plate/class/document vehicle conflicts, cross-account claims, prompt-injection attempts, active insurer clearance flags, or ineligible policy unless cleared via `fraud_investigation -> not_fraud -> fraud_cleared_review`.

### 4.3 Policy-Aware Settlement Arithmetic (`settlement_calculation`)

1. If `approved_amount_override` is provided by a claims officer: `approved_basis = min(reported_basis, override)`.
2. Else if `zero_depreciation == False`:
   - `parts_depreciation` deducts **IMT-23** material depreciation (`50%` on `plastic_nylon_rubber` / `electrical` / plastic bumper-clip-trim items; `0%` on `metal` / `glass`).
   - `excluded_consumables` sums non-covered consumable items unless a Consumables or Zero-Dep add-on is active.
   - `approved_basis = max(0, reported_basis - parts_depreciation - excluded_consumables)`.
3. Else (`zero_depreciation == True`): `approved_basis = reported_basis` (`parts_depreciation = 0`, `excluded_consumables = 0`).
4. `approved_amount = min(approved_basis, coverage_limit)`; `recommended_payout = max(0, approved_amount - deductible)`.

---

## 5. REST API Surface & Frontend Routes

### 5.1 Core Backend Endpoints (`:8000`)

| Group | Method & Path | Purpose |
|---|---|---|
| **Auth** | `POST /auth/policy-extract`, `POST /auth/register`, `POST /auth/login`, `GET /auth/me` | Policy PDF AI prefill, insurer verification on registration, JWT issuance. |
| **Policies** | `GET /policies/demo-vehicles`, `GET /policies/mine`, `POST /policies/extract`, `POST /policies` | Supported vehicle profiles, multi-vehicle garage listing, add additional insured policy. |
| **Claims** | `POST /claims`, `GET /claims`, `GET /claims/review-queue`, `GET/DELETE /claims/{id}` | Draft CRUD & 4-tab staff queue (`actionable`, `auto_approved`, `handled`, `all`). |
| **Workflow** | `POST /claims/{id}/submit`, `POST /claims/{id}/resubmit`, `GET /claims/{id}/assessment/progress`, `GET /claims/{id}/assessment`, `POST /claims/{id}/assessment/retry`, `POST /claims/{id}/assessment/review` | Trigger/resubmit LangGraph run (supports `?async_mode=true` `202 Accepted`), poll live progress, fetch assessment, retry failed/degraded node runs, submit HITL decision. |
| **Outputs & AI** | `GET /claims/{id}/settlement/advice.pdf`, `POST /claims/{id}/copilot` | Branded Settlement Advice PDF; stateful Case Copilot Q&A (up to 5 ReAct steps, 6 tools, 6000-char history turns). |
| **Evidence** | `POST /claims/{id}/images`, `POST /claims/{id}/documents`, `GET /claims/{id}/evidence`, `GET /claims/{id}/images/{eid}/content`, `GET /claims/{id}/documents/{eid}/content`, `DELETE ...` | Multipart upload + EXIF/PDF/dHash extraction & authorized preview/deletion. |
| **Analytics & Health** | `GET /analytics/overview`, `GET /health`, `GET /health/ready` | Staff telemetry metrics (`AgentExecutionLog` P95, STP rate, anomaly counts) & readiness probe. |

### 5.2 Insurer Verification Gateway Endpoints (`:8010`)

- `GET /health`
- `GET /api/v1/policies` · `POST /api/v1/policies/issue` · `POST /api/v1/policies/{policy_number}/cancel`
- `POST /api/v1/policies/verify` (authoritative active status, date-range, vehicle & policyholder verification)
- `POST /api/v1/policies/claim-clearance` (total-loss / cancellation / claim-date clearance flags)

### 5.3 Angular SPA Routes (`frontend/src/app/app.routes.ts`)

| Route | Guard | View |
|---|---|---|
| `/login`, `/register` | `guestGuard` | Sign-in and 3-step Insurer-Verified Policy Registration |
| `/claims` | `customerGuard` | Customer Claims Dashboard & status summary |
| `/policies` | `customerGuard` | Multi-Vehicle & Policy Garage (add vehicles via Policy PDF) |
| `/claims/new` | `customerGuard` | Claim Intake Form with Live In-App Camera / Gallery & PDF Upload |
| `/claims/:id` | `authGuard` | Dual-mode Case Workspace (Customer reactive tracker/advice PDF vs Staff Decision Brief, Forensics, Catalog Checks, ReAct Trace & Case Copilot) |
| `/review-queue` | `staffGuard` | Claims Officer & Fraud Investigator 4-Bucket Triage Queue |
| `/analytics` | `staffGuard` | AI & Ops Analytics Dashboard (STP, risk tiers, active signals, node P95 telemetry) |
