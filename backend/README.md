# Vehicle Insurance Claim Assessment Backend

FastAPI + LangGraph (`demo-v2`, State Schema `v5`) orchestration service backed by MySQL 8 (`InnoDB`), an external Insurer Verification Gateway (`:8010`), and OpenAI-compatible multimodal AI adapters.

## Key Capabilities

- **Auth & Insurer-Verified Onboarding:** JWT bearer auth (`customer`, `claims_officer`, `fraud_investigator`, `admin`), Policy PDF extraction (`gemini-2.5-flash-lite`), multi-vehicle garage (`/policies`), and live verification against `insurer-service` (`:8010`) via `X-Insurer-Key`.
- **Evidence Forensics & Provenance:** Pillow EXIF hardware/MakerNote inspection, PDF Creator/Producer/timestamp tampering checks, C2PA marker scan, 64-bit `dHash` perceptual image matching, and SHA-256 deduplication.
- **Parallel LangGraph Assessment & Async Execution:** Supports synchronous and `?async_mode=true` (`202 Accepted`) background execution with `/assessment/progress` live telemetry and partial-failure recovery via `POST /claims/{id}/assessment/retry`.
- **Self-Healing Structured Outputs & Prompt-Injection Defense:** Automatic JSON schema self-repair turns in `openai_fraud.py` and `openai_investigator.py`, paired with `<untrusted_data>` XML delimiter sandboxing (`prompt_safety.py`) and `prompt_injection_attempt` risk-floor escalation.
- **Repair Catalog v3 & Hybrid RRF IMT RAG:** Benchmarks garage quotes against MySQL `RepairCostCatalog` (`repair-kb-2026-12-v3`, with optional Tavily web fallback), validates GST <= 28% and CTL (>= 75% IDV), and retrieves top clauses from an 18-clause IMT & endorsement corpus via **Hybrid Dense-Vector + BM25 + Rule-Boosted RRF RAG** (`policy_rag.py`).
- **Centralized Reconciliation, Approval Gates & IMT-23 Settlement:** Reconciles image pixels vs EXIF/dHash/identity conflicts, computes calibrated `risk_floor` + `approval_eligibility` gates, enforces officer/investigator HITL transitions, applies IMT-23 material depreciation & consumables rules (waived when Zero-Dep is active), and renders a **Settlement Advice PDF** via `settlement_pdf.py`.
- **Interactive Case Copilot & Ops Analytics:** Staff-only 6-tool Case Copilot (`POST /claims/{id}/copilot`, including read-only `calculate_provisional_settlement`) and `/analytics/overview` node latency / anomaly / STP telemetry.

## Setup & Local Run

1. Create a virtual environment and install dependencies:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements-dev.txt
   ```
   (Or run `pip install -r requirements.txt` at the repo root for both `backend` and `insurer-service`.)
2. Configure `backend/.env` from [backend/.env.example](./.env.example).
3. Ensure MySQL 8 is running and `insurer-service` is active on `:8010`.
4. Run migrations and start the API:

```powershell
cd backend
python -m alembic upgrade head
python -m uvicorn app.main:create_app --factory --port 8000 --reload
```

## Verification & Evals

```powershell
python -m ruff check backend insurer-service
python -m pytest backend/tests

cd backend
python -m evals.run_eval
```

API health checks: `GET /health` and `GET /health/ready`.
