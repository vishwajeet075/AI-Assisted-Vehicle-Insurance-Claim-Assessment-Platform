# Claimwise — Vehicle Insurance Claim Assessment Platform

An end-to-end intelligent motor claims platform built with **Angular 20**, **FastAPI**, **LangGraph**, **MySQL 8.0**, and a companion **Insurer Verification Gateway microservice**. It orchestrates multimodal AI intake (damage vision, PDF line-item extraction, behavioral anomaly analysis, conditional ReAct investigation, and an interactive Case Copilot) behind deterministic rules for insurer registry verification, EXIF/PDF/C2PA/dHash forensics, evidence consistency reconciliation, risk-floor scoring, approval blocking gates, and policy-aware IMT-23 settlement math.

![End-to-End Platform Architecture](./docs/architecture-diagram.png)

## Core Capabilities

- **Insurer-Verified Policy Onboarding & Multi-Vehicle Garage:** Customers register by uploading a Policy PDF. `gemini-2.5-flash-lite` extracts policy details and verifies policy validity, ownership, dates, IDV, and add-ons against the separate **Insurer Verification Gateway** (`:8010`). Policyholders can manage multiple vehicles under `/policies`.
- **Provenance-Aware Evidence Intake:** Supports **Live In-App Camera Capture** (eligible for straight-through auto-approval) and Gallery Upload (automatically routed for claims-officer provenance review), alongside Garage Estimate PDFs (with optional manual repair amount).
- **Parallel LangGraph Assessment (`demo-v2`, State v5) & Async Execution:** Supports both synchronous execution and non-blocking **`202 Accepted` background assessment** (`?async_mode=true`) with live progress polling (`/assessment/progress`), fanning out `claim_intake -> damage_assessment`, `policy_verification`, `estimate_extraction` (with reflection pass), and `claim_history` + media forensics concurrently with MySQL checkpointing.
- **Self-Healing Structured Outputs & Partial-Failure Recovery:** Fraud analysis and the ReAct investigator run automatic JSON schema self-repair turns on malformed/truncated LLM replies, and Claims Officers/Admins can trigger `/assessment/retry` whenever any individual agent step fails or degrades inside a `review_required` run.
- **Anti-AI, EXIF, PDF, Prompt-Injection & Perceptual Forensics:** Combines Pillow EXIF MakerNote/software checks (`Adobe Photoshop`, timestamps), PDF Creator/Producer (`Canva`, creation vs modification dates), C2PA AI-marker scanning, 64-bit perceptual `dHash` cross-claim/cross-account matching, Vision AI `photo_authenticity`, and `<untrusted_data>` XML prompt-injection sandboxing + risk-floor escalation.
- **Repair Catalog v3 & Hybrid Dense + BM25 RRF IMT RAG:** Benchmarks line items against `vehicle_catalog`, `repair_taxonomy`, and `catalog_price_entries` (`repair-kb-2026-12-v3`, with optional Tavily fallback), validates GST ≤ 28%, checks Constructive Total Loss (`>= 75%` IDV per IMT-28), verifies empaneled workshops (`GAR-...`), and retrieves top grounded clauses across an 18-clause IMT & endorsement corpus via **Reciprocal Rank Fusion (Dense Vector Cosine + BM25 + Tariff Tag Boosts)**.
- **Centralized Consistency, Risk Floors & Approval Blocking Gates:** Deterministic reconciliation ensures forensic/identity/dHash conflicts override photorealistic pixel appearance. `fraud_scoring` reports `base_score`, corroborated `risk_floor` (`45–98`), final `score`, and hard `approval_eligibility` gates so critical risks block officer approval until cleared by a Fraud Investigator (`not_fraud` -> `fraud_cleared_review`).
- **Policy-Aware Settlement & Branded Advice PDF:** Computes `IMT-23` material depreciation on plastic/rubber/nylon/electrical parts (waived when Zero-Depreciation is active), deducts excluded consumables unless Consumables/Zero-Dep cover applies, caps at `coverage_limit`, subtracts `deductible`, and generates a downloadable **Settlement Advice PDF** (`/claims/{id}/settlement/advice.pdf`).
- **Autonomous ReAct Investigator, Interactive Case Copilot & AI Ops Telemetry:** Escalates complex cases to a 5-tool ReAct `claim_investigator`, empowers claims staff with a 6-tool stateful **Case Copilot** (including `calculate_provisional_settlement`), and tracks STP rate, risk mixes, active anomalies, and per-node latency P95 on `/analytics`.

## Technology Stack

| Layer | Technology |
|---|---|
| Frontend Portals | Angular 20, Angular Material, Tailwind CSS (`http://localhost:4200`) |
| Core Backend API & Orchestrator | Python 3.12, FastAPI, LangGraph, Pydantic v2, built-in PDF generator (`http://localhost:8000`) |
| Insurer Verification Gateway | Standalone FastAPI microservice + SQLite Policy Registry (`http://localhost:8010`) |
| Database & Checkpointer | MySQL 8.0+ (`InnoDB`, SQLAlchemy Async + Alembic, LangGraph MySQL checkpointer) |
| Model Routing (OpenAI-Compatible) | `gemini-2.5-flash` (intake/extract), `gemini-2.5-flash-lite` (policy PDF), `qwen.qwen3-vl-235b-a22b` (vision), `claude-sonnet-5` (policy/fraud/investigator/copilot) |
| Auth & Security | JWT bearer tokens (`role` claim), strict RBAC privacy boundary, MIME/size checks, SHA-256 + dHash |

## Local Setup & Running

### Prerequisites
- Python 3.12+
- Node.js 20+ / npm (for Angular frontend)
- MySQL 8.0+ running locally

### 0. Create & Activate Python Virtual Environment (New Machine Setup)
```powershell
# Windows PowerShell (from repo root)
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```
```bash
# macOS / Linux (from repo root)
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 1. Insurer Verification Gateway (`:8010`)
```powershell
cd insurer-service
python -m uvicorn app:app --port 8010 --reload
```

### 2. Core FastAPI Backend (`:8000`)
Copy `backend/.env.example` to `backend/.env`, configure `APP_DATABASE_URL`, `APP_JWT_SECRET`, `APP_LLM_API_KEY`, `APP_INSURER_API_BASE_URL=http://127.0.0.1:8010`, and `APP_INSURER_API_KEY=dev-insurer-gateway-key`, then migrate and start:
```powershell
cd backend
python -m alembic upgrade head
python -m uvicorn app.main:create_app --factory --port 8000 --reload
```

### 3. Angular Frontend (`:4200`)
```powershell
cd frontend
npm install
npm start
```

## Verification & Evaluation Commands

```powershell
# Backend lint & test suite (188 tests)
python -m ruff check backend insurer-service
python -m pytest backend/tests

# Golden GenAI workflow & payout evaluation scorecard (8 golden scenarios)
cd backend
python -m evals.run_eval

# Frontend production build & Karma unit suite (32 tests)
cd frontend
npm run build
npx ng test --watch=false --browsers=ChromeHeadless
```

## Documentation & Diagrams

- [High-Level Design (HLD)](./docs/high-level-design.md)
- [Low-Level Design (LLD)](./docs/low-level-design.md)
- [End-to-End Platform Architecture Diagram](./docs/architecture-diagram.png)
- [Full LangGraph Workflow Diagram](./docs/langgraph-workflow.png)
- [Customer Journey & Workflow Diagram](./docs/customer-workflow.png)
