# Claimwise — AI-Assisted Vehicle Insurance Claim Assessment Platform

An end-to-end intelligent motor claims platform built with **Angular 20**, **FastAPI**, **LangGraph**, **MySQL 8.0**, and a companion **Insurer Verification Gateway microservice**. It orchestrates multimodal AI intake (damage vision, PDF line-item extraction, behavioral anomaly analysis, conditional ReAct investigation, and an interactive Case Copilot) behind deterministic rules for insurer registry verification, EXIF/PDF/C2PA/dHash forensics, evidence consistency reconciliation, risk-floor scoring, approval blocking gates, and policy-aware IMT-23 settlement math.

> [!NOTE]
> **Live Hosted Demo:** [https://vehicle-insurance-claim-assessment.onrender.com](https://vehicle-insurance-claim-assessment.onrender.com)  
> *Hosted on Render free tier — if the backend & insurer gateway are asleep, the first request takes ~45–60 seconds to wake up (the UI automatically warms the server and displays a live status banner).*  
> To register a new customer account on the live app, download any valid sample policy PDF (valid through **2029**) from [`insurer-service/sample_pdfs/`](./insurer-service/sample_pdfs) and upload it on `/register`.

> [!IMPORTANT]
> **🎥 VIDEO WALKTHROUGH (COMING SOON):** **[▶ Watch End-to-End Platform Demo Video (Add Link Here)](#)**

![End-to-End Platform Architecture](./docs/architecture-diagram.png)

## Platform Showcase

| Customer Portal & Login | Claim Intake & Evidence Upload |
|---|---|
| ![Login Portal](./docs/screenshots/01-login-portal.png) | ![New Claim](./docs/screenshots/03-new-claim.png) |
| **Claims Officer Decision Brief (Risk Floor & Gates)** | **Autonomous AI Investigator (ReAct Tool Trace)** |
| ![Officer Decision Brief](./docs/screenshots/04-officer-decision-brief.png) | ![AI Investigator Brief](./docs/screenshots/05-ai-investigator-brief.png) |
| **Interactive Case Copilot & Repair Benchmarks** | **EXIF / C2PA Forensics & Review History** |
| ![Case Copilot](./docs/screenshots/06-case-copilot.png) | ![Evidence Forensics](./docs/screenshots/07-evidence-forensics.png) |
| **AI & Claims Telemetry Overview** | **LangGraph Node & LLM Latency Telemetry** |
| ![AI Ops Telemetry](./docs/screenshots/08-ai-ops-telemetry.png) | ![LangGraph Latency](./docs/screenshots/09-langgraph-latency.png) |

## Core Capabilities

- **Insurer-Verified Policy Onboarding & Multi-Vehicle Garage:** Customers register by uploading a Policy PDF. The LLM extracts policy details and verifies policy validity, ownership, dates, IDV, and add-ons against the separate **Insurer Verification Gateway** (`:8010`). Policyholders can manage multiple vehicles under `/policies`.
- **Provenance-Aware Evidence Intake:** Supports **Live In-App Camera Capture** (eligible for straight-through auto-approval) and Gallery Upload (automatically routed for claims-officer provenance review), alongside Garage Estimate PDFs (with optional manual repair amount). Evidence bytes are persisted in MySQL `LONGBLOB` (`evidence_blobs`) so uploads survive ephemeral container restarts.
- **Parallel LangGraph Assessment (`demo-v2`, State v5) & Async Execution:** Supports both synchronous execution and non-blocking **`202 Accepted` background assessment** (`?async_mode=true`) with live progress polling (`/assessment/progress`), fanning out `claim_intake -> damage_assessment`, `policy_verification`, `estimate_extraction` (with reflection pass), and `claim_history` + media forensics concurrently with MySQL checkpointing.
- **Self-Healing Structured Outputs & Partial-Failure Recovery:** Fraud analysis and the ReAct investigator run automatic JSON schema self-repair turns on malformed/truncated LLM replies, and Claims Officers/Admins can trigger `/assessment/retry` whenever any individual agent step fails or degrades inside a `review_required` run.
- **Anti-AI, EXIF, PDF, Prompt-Injection & Perceptual Forensics:** Combines Pillow EXIF MakerNote/software checks (`Adobe Photoshop`, timestamps), PDF Creator/Producer (`Canva`, creation vs modification dates), C2PA AI-marker scanning, 64-bit perceptual `dHash` cross-claim/cross-account matching, Vision AI `photo_authenticity`, and `<untrusted_data>` XML prompt-injection sandboxing + risk-floor escalation.
- **Repair Catalog v3 & Hybrid Dense + BM25 RRF IMT RAG:** Benchmarks line items against `vehicle_catalog`, `repair_taxonomy`, and `catalog_price_entries` (`repair-kb-2026-12-v3`, with optional Tavily fallback), validates GST ≤ 28%, checks Constructive Total Loss (`>= 75%` IDV per IMT-28), verifies empaneled workshops (`GAR-...`), and retrieves top grounded clauses across an 18-clause IMT & endorsement corpus via **Reciprocal Rank Fusion (Dense Hash-Vector Cosine + BM25 + Tariff Tag Boosts)**.
- **Centralized Consistency, Risk Floors & Approval Blocking Gates:** Deterministic reconciliation ensures forensic/identity/dHash conflicts override photorealistic pixel appearance. `fraud_scoring` reports `base_score`, corroborated `risk_floor` (`45–98`), final `score`, and hard `approval_eligibility` gates so critical risks block officer approval until cleared by a Fraud Investigator (`not_fraud` -> `fraud_cleared_review`).
- **Policy-Aware Settlement & Branded Advice PDF:** Computes `IMT-23` material depreciation on plastic/rubber/nylon/electrical parts (waived when Zero-Depreciation is active), deducts excluded consumables unless Consumables/Zero-Dep cover applies, caps at `coverage_limit`, subtracts `deductible`, and generates a downloadable **Settlement Advice PDF** (`/claims/{id}/settlement/advice.pdf`).
- **Autonomous ReAct Investigator, Interactive Case Copilot & AI Ops Telemetry:** Escalates complex cases to a 5-tool ReAct `claim_investigator`, empowers claims staff with a 6-tool stateful **Case Copilot** (including `calculate_provisional_settlement`), and tracks STP rate, risk mixes, active anomalies, and per-node latency P95 on `/analytics`.

## Technology Stack

| Layer | Technology |
|---|---|
| Frontend Portals | Angular 20, Angular Material, Tailwind CSS |
| Core Backend API & Orchestrator | Python 3.12, FastAPI, LangGraph, Pydantic v2, built-in PDF generator |
| Insurer Verification Gateway | Standalone FastAPI microservice + SQLite Policy Registry |
| Database & Checkpointer | MySQL 8.0+ (`InnoDB`, SQLAlchemy Async + Alembic, LangGraph MySQL checkpointer, `LONGBLOB` evidence store) |
| Model Routing (OpenAI-Compatible) | Configurable per-node routing via `APP_*_MODEL` (Gemini, OpenAI, or any OpenAI-compatible gateway) |
| Auth & Security | JWT bearer tokens (`role` claim), Argon2 password hashing, strict RBAC privacy boundary, MIME/size checks, SHA-256 + dHash |

## Local Setup & Running

### Prerequisites
- Python 3.12+
- Node.js 20+ / npm (for Angular frontend)
- MySQL 8.0+ running locally (with an empty database created, e.g. `CREATE DATABASE vehicle_claim_assessment;`)

### 1. Create & Activate Python Virtual Environment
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

### 2. Start the Insurer Verification Gateway (`:8010`)
```powershell
cd insurer-service
python -m uvicorn app:app --port 8010 --reload
```
*(Valid sample policy PDFs for registration testing are located in [`insurer-service/sample_pdfs/`](./insurer-service/sample_pdfs).)*

### 3. Configure, Migrate, Seed & Start the Core Backend (`:8000`)
Copy `backend/.env.example` to `backend/.env` and update:
- `APP_DATABASE_URL`: your local MySQL connection string (`mysql+asyncmy://user:password@127.0.0.1:3306/vehicle_claim_assessment`)
- `APP_JWT_SECRET`: any random 32+ character string
- `APP_LLM_API_KEY`, `APP_LLM_BASE_URL`, and `APP_*_MODEL`: your OpenAI-compatible LLM provider (e.g. Google Gemini `https://generativelanguage.googleapis.com/v1beta/openai/` with `gemini-3.5-flash`)
- `APP_SEED_OFFICER_EMAIL` / `APP_SEED_OFFICER_PASSWORD` and `APP_SEED_INVESTIGATOR_EMAIL` / `APP_SEED_INVESTIGATOR_PASSWORD` (12+ chars) so you can log in to the Staff & Fraud Investigator portals locally

Then run migrations, seed the repair catalog + staff accounts, and start FastAPI:
```powershell
cd backend
python -m alembic upgrade head
python -m app.db.seed
python -m uvicorn app.main:create_app --factory --port 8000 --reload
```
*(Alternative: you can also create privileged staff accounts interactively via `python -m app.auth.bootstrap_user --email ... --role claims_officer`.)*

### 4. Start the Angular Frontend (`:4200`)
```powershell
cd frontend
npm install
npm start
```
Open `http://localhost:4200`:
- **Register as a Customer:** Click **Create an account** and upload any PDF from `insurer-service/sample_pdfs/` (e.g. `BAL-2026-1209-F1.pdf`).
- **Sign in as Staff:** Log in on `/login` using the `APP_SEED_OFFICER_EMAIL` or `APP_SEED_INVESTIGATOR_EMAIL` credentials you configured in `backend/.env`.

## Verification & Evaluation Commands

```powershell
# Backend lint & test suite
python -m ruff check backend insurer-service
python -m pytest backend/tests

# Golden GenAI workflow & payout evaluation scorecard (8 golden scenarios)
cd backend
python -m evals.run_eval

# Frontend production build & Karma unit suite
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
