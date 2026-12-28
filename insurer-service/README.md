# Demo Insurer Verification Gateway

A standalone FastAPI + SQLite microservice simulating external motor insurer registries (`Claimwise Motor Assurance Ltd.` and `Apex General Insurance Ltd.`).

## Run locally

With your project venv activated (or standalone after `pip install -r insurer-service/requirements.txt`):

```powershell
python -m uvicorn app:app --app-dir .\insurer-service --host 127.0.0.1 --port 8010
```

Interactive Swagger docs: `http://127.0.0.1:8010/docs`  
Default API key header (`X-Insurer-Key`): `dev-insurer-gateway-key`

## Endpoints
- `GET /health` — service health check
- `GET /api/v1/policies` — list all seeded / issued insurer policies
- `POST /api/v1/policies/issue` — issue or update a policy in the insurer registry
- `POST /api/v1/policies/{policy_number}/cancel` — mark a policy cancelled mid-term (great for testing claim-time clearance failures!)
- `POST /api/v1/policies/verify` — strict registration/add-policy verification (existence, KYC holder match, status/64VB, own-damage eligibility, vehicle identity, and PDF tamper detection)
- `POST /api/v1/policies/claim-clearance` — live claim-time incident-date re-verification
