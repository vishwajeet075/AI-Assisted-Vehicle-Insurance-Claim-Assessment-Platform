# High-Level Design (HLD) — Claimwise Vehicle Insurance Claim Assessment Platform

## 1. Purpose & Architectural Philosophy

Claimwise automates end-to-end motor own-damage insurance claim assessment using bounded GenAI specialists coordinated by a deterministic **LangGraph** state machine (`demo-v2`, State Schema `v5`). The central design invariant is **separation of interpretation from authority**:

- **LLMs / VLMs interpret unstructured inputs** (incident text, policy PDFs, crash photos, garage estimate line items, behavioral narratives, ReAct investigation synthesis, and Case Copilot Q&A).
- **Deterministic domain rules hold decision authority** over insurer registry verification, evidence provenance reconciliation, market price benchmarking, fraud risk floors, approval blocking gates, human-in-the-loop (HITL) transitions, and IMT-23 settlement math.

![End-to-End Platform Architecture](./architecture-diagram.png)

---

## 2. System Boundaries & Components

| Component | Port / Runtime | Responsibilities |
|---|---|---|
| **Angular Frontend** | `:4200` (Angular 20, Material, Tailwind) | Role-isolated Customer Portal (`/policies`, `/claims`, `/claims/new`, `/claims/:id`) and Staff Portal (`/review-queue`, `/claims/:id`, `/analytics`), reactive pipeline telemetry stepper, live in-app camera capture, and interactive Case Copilot UI. |
| **Core FastAPI Backend** | `:8000` (Python 3.12, Uvicorn) | JWT authentication & RBAC, Policy PDF extraction, multipart evidence upload & safety checks, EXIF/PDF/C2PA/dHash forensics, LangGraph execution service with MySQL checkpointing, IMT Tariff RAG, Settlement Advice PDF generation, and Analytics API. |
| **Insurer Verification Gateway** | `:8010` (FastAPI + SQLite Registry) | External insurer microservice (`Claimwise Motor Assurance Ltd.` & `Apex Shield General Insurance`) exposing `/api/v1/policies/verify`, `/api/v1/policies/claim-clearance`, `/api/v1/policies/issue`, and `/api/v1/policies/{policy_number}/cancel`. |
| **MySQL 8.0 Database** | InnoDB + LangGraph Checkpointer | Stores domain entities, `AgentExecutionLog` telemetry, structured extractions/validations, fraud assessments, settlements, `ClaimReview` audit trail, timeline milestones, and `RepairCostCatalog` v3 tables. |
| **Evidence Object Store** | Local filesystem store | Stores uploaded Policy PDFs, crash photographs, and garage repair estimates keyed by SHA-256 and UUID object keys. |
| **OpenAI-Compatible LLM Gateway** | HTTPS API + Optional Tavily | Hosts `gemini-2.5-flash`, `gemini-2.5-flash-lite`, `qwen.qwen3-vl-235b-a22b`, and `claude-sonnet-5` behind strict Pydantic schema validation and timeouts. |

---

## 3. Actors, Roles & Privacy Boundary

| Role | Access Scope | Strictly Withheld |
|---|---|---|
| **Customer (`customer`)** | Manage own multi-vehicle policies, draft/submit/resubmit claims, live-camera or gallery evidence upload, view plain-language milestones, view payout summary & download Settlement Advice PDF. | Risk scores, anomaly indicators, fraud floor triggers, dHash matches, EXIF tamper warnings, investigator briefs, internal officer comments, Case Copilot. |
| **Claims Officer (`claims_officer`)** | View 4-bucket Review Queue (`Actionable`, `Auto-approved`, `Handled`, `All`), inspect Officer Decision Brief & approval gates, request evidence, adjust override basis, approve/reject eligible claims, refer to fraud, use Case Copilot, view `/analytics`. | Adjudicating claims actively locked in `fraud_investigation` until cleared. |
| **Fraud Investigator (`fraud_investigator`)** | Review `fraud_investigation` queue, inspect ReAct investigator tool trace, cross-account/dHash matches & EXIF forensics, decide `not_fraud` (unlocks `fraud_cleared_review`) or `fraud_confirmed`. | Direct customer-side claim editing. |
| **Admin (`admin`)** | Full staff queue, investigation adjudication, and AI & Ops Analytics oversight. | N/A |

---

## 4. End-to-End Customer & Lifecycle Flow

![Customer Claim Journey & Provenance-Gated Experience](./customer-workflow.png)

1. **Insurer-Verified Multi-Vehicle Onboarding:** Policyholders upload a PDF policy; the backend extracts structured terms (`gemini-2.5-flash-lite`) and validates policy status, coverage window, registration, and policyholder identity against the Insurer Verification Gateway (`:8010`). Expired or cancelled policies remain readable for history but cannot open new claims. Additional vehicles can be added anytime on `/policies`.
2. **Claim Creation & Camera Provenance Gate:** Customers select an insured vehicle, enter a non-future incident date and narrative, attach crash photos via **Live In-App Camera Capture** or gallery upload, and attach a Garage Estimate PDF (optional reported amount). Only live-camera or hardware-authenticated EXIF captures qualify for clean straight-through auto-approval.
3. **Async Reactive Assessment Execution (`202 Accepted`):** Submitting with `?async_mode=true` moves the claim to `processing`, returns `202 Accepted` immediately, and runs the LangGraph workflow in the background while `/claims/:id` polls `/assessment/progress` for live node telemetry. Any partial step failure can be re-executed by staff via `/assessment/retry`.
4. **Action Loop & Resubmission:** If staff choose `request_more_evidence`, the claim shifts to `needs_input` (**Action Required**) with customer-safe instructions; uploading refreshed files and clicking **Resubmit** runs a new assessment cycle while preserving timeline audit continuity.
5. **Final Resolution & Settlement Advice:** Claims conclude as `approved`, `rejected`, or `fraud_confirmed`, with approved claims surfacing itemized payout breakdowns and a branded **Settlement Advice PDF**.

---

## 5. LangGraph Orchestration & Governance Design

![Complete LangGraph Claim Assessment & Governance Workflow](./langgraph-workflow.png)

1. **Pre-Flight Gate (`validate_submission` -> `dispatch_parallel`):** Validates active policy status and presence of both image and garage-estimate evidence; incomplete submissions bypass parallel AI directly to `human_review`.
2. **Concurrent Specialist Fan-Out:**
   - `claim_intake` (`gemini-2.5-flash`) parses accident type, claimed impact zones, and flood/fire risk, feeding into `damage_assessment` (`qwen.qwen3-vl-235b-a22b`) for part detection, severity, license plate OCR, vehicle class, and `photo_authenticity`.
   - `policy_verification` (`claude-sonnet-5` + Insurer Gateway API) checks real-time coverage eligibility, add-ons, IDV, and insurer clearance flags (total-loss history, cancellation).
   - `estimate_extraction` (`gemini-2.5-flash`) extracts structured repair lines, garage name, estimate date, document incident date, and document vehicle, automatically running a second **reflection pass** if line items diverge from reported total.
   - `claim_history` queries prior customer/vehicle filings, cross-account claims on the same plate, 180-day repeat part claims, SHA-256 exact duplicates, 64-bit `dHash` perceptual image similarities, and stored EXIF/C2PA/PDF forensics.
3. **Pricing Benchmark, Reconciliation & IMT RAG (`market_repair_estimation` -> `estimate_validation`):**
   - Matches scopes against MySQL `RepairCostCatalog` (`repair-kb-2026-12-v3`, covering Tata Nexon, Maruti Suzuki Baleno, and Hyundai i20, with optional Tavily web-pricing enrichment for uncovered lines).
   - Computes range alignment and exact `midpoint_deviation_pct`, validates GST ≤ 28%, flags Constructive Total Loss (`>= 75%` IDV), checks `verify_garage_provenance` (`GAR-...`), retrieves top-4 grounded clauses across an 18-clause IMT & endorsement corpus via **Hybrid Dense-Vector + BM25 + Rule-Boosted RRF RAG** (`policy_rag`), and runs `_reconcile_evidence_consistency` so metadata/dHash/identity conflicts always override photorealistic pixels.
4. **Prompt-Injection Defense, Calibrated Scoring & Approval Blocking Gates (`fraud_analysis` -> `fraud_scoring`):**
   - Untrusted text inputs are sandboxed inside `<untrusted_data>` XML delimiters (`prompt_safety.py`) with adversarial prompt-injection scanning (`prompt_injection_attempt`). Structured outputs in `fraud_analysis` and `claim_investigator` use automatic JSON schema self-repair turns on malformed responses.
   - Combines `claude-sonnet-5` anomaly analysis with deterministic feature weighting (`base_score`), corroborated `risk_floor` (`45–98`, including high floor escalation on prompt-injection detection), and `_compute_approval_eligibility` (`eligible`, `review_required`, or `blocked`).
5. **Conditional ReAct Investigator & Routing (`claim_investigator` -> `route_claim`):**
   - Invokes a bounded multi-step ReAct `claim_investigator` (`claude-sonnet-5` + 5 investigation tools + IMT RAG) whenever risk score ≥ 30, CTL risk triggers, cross-account/duplicate evidence appears, policy exclusions fire, or forensics detect tampering.
   - `route_claim` permits `auto_approve` **only** when eligible, score < 30, 100% catalog coverage, verified live/hardware photo provenance, and zero approval blockers. All other cases pause at `human_review` via LangGraph `interrupt()`.
6. **HITL Governance & Policy-Aware Settlement (`apply_review_decision` -> `settlement_calculation`):**
   - Blocks officer `approve` calls if `approval_eligibility == "blocked"` unless cleared via `fraud_investigation -> not_fraud -> fraud_cleared_review`.
   - Applies optional officer override, or else computes **IMT-23** material depreciation on plastic/rubber/nylon/electrical parts (waived when `zero_depreciation=True`) and deducts excluded consumables unless Consumables/Zero-Dep cover is active, capping at `coverage_limit` minus `deductible`.

---

## 6. Decision Support, Copilot & Operations Observability

- **Interactive Case Copilot (`/claims/{id}/copilot`):** Staff-only assistant with full `ClaimState` + DB extraction reconstruction and 6 read-only tools (`inspect_policy_and_exclusions`, `inspect_evidence_integrity`, `inspect_estimate_line_outliers`, `lookup_catalog_part_benchmark`, `lookup_policy_wording_clauses`, `calculate_provisional_settlement`). Hard-instructed never to authorize bypassed payouts.
- **AI & Ops Analytics Dashboard (`/analytics`):** Aggregates straight-through processing (STP) rate, claimed vs saved exposure, risk-tier mix, catalog match coverage, ReAct invocation rate, top active fraud/forensic triggers, and per-node P95 latency directly from `AgentExecutionLog`.
- **Golden GenAI Evaluation Harness (`backend/evals/run_eval.py`):** Offline regression suite of 8 golden scenarios continuously verifying routing accuracy, approval-blocking gates, adversarial prompt-injection escalation, RAG clause retrieval, and IMT-23 settlement math.
