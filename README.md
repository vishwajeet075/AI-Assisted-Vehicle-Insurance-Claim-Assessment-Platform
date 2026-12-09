# Vehicle Insurance Claim Assessment Platform

An educational Angular and FastAPI application that demonstrates a vehicle-claim lifecycle with LangGraph orchestration, bounded model-backed analysis, deterministic rules, claims-officer review, investigator handoff, and customer-safe progress updates.

> **Important:** This is an educational demo, not an insurer service. Local mode accepts customer-confirmed policy details without independent authentication so you can test registration and claims. Use synthetic data only. Production mode still requires an independent ownership verifier. Risk scores are not fraud probabilities; settlement figures are recommendations, not payments.

## What it demonstrates

- Policy PDF extraction and customer confirmation for local educational testing; this does not authenticate policy ownership.
- Claim creation with vehicle images and garage-estimate evidence.
- Parallel policy, damage, estimate-extraction, and claim-history analysis coordinated by LangGraph.
- Vehicle-specific repair-reference ranges, with illustrative assumptions clearly distinguished from public references.
- Deterministic routing and payout arithmetic, role-validated human review, fraud-investigation referral, and a persisted claim journey.
- Separate customer and staff workspaces with role-based access.

Local mode records submitted policies as `customer_confirmed` and permits demo eligibility based on those customer-confirmed facts. Production and test modes remain fail-closed unless an independently trusted verifier is injected through `create_app(policy_ownership_verifier=...)`; no production verifier is included. The repair catalog currently supports only the three vehicle profiles exposed by the API. Graph execution runs synchronously in the API process; there is no worker queue or external email/SMS delivery.

## Technology

| Area | Stack |
|---|---|
| Customer and staff UI | Angular 20, Angular Material, Tailwind CSS |
| API and workflow | Python 3.12, FastAPI, LangGraph, LangChain |
| Database | MySQL 8.0.19+ |
| Authentication | JWT bearer tokens, role-based authorization |
| Model access | Configurable OpenAI-compatible provider endpoint |
| Tests | Pytest, Angular test runner |

LangSmith is not currently integrated. Persisted node-execution records and optional local terminal trace output are available; tracing is disabled by default.

## Run locally

See the detailed setup instructions in [backend/README.md](./backend/README.md) and [frontend/README.md](./frontend/README.md). In brief:

1. Install Python 3.12, Node.js/npm, and a compatible MySQL version.
2. Create a local backend environment and copy `backend/.env.example` to `backend/.env`.
3. Configure local MySQL and a fresh JWT signing secret in the ignored `.env`.
4. Apply migrations through Alembic `head` and load only synthetic demo fixtures.
5. Start the FastAPI backend and Angular frontend using their documented commands.

Never commit `.env` files, uploaded evidence, database exports, provider keys, or signing secrets.

## Documentation and diagrams

- [Documentation index](./docs/README.md)
- [Architecture vision](./docs/architecture-vision.md)
- [High-level design](./docs/high-level-design.md)
- [LangGraph workflow](./docs/langgraph-workflow.md)
- [Agent and node design](./docs/agent-design.md)
- [State design](./docs/state-design.md)
- [Database model](./docs/database-er-diagram.md)
- [Claim flow](./docs/langgraph-claim-flow.jpg)
- [Orchestration map](./docs/langgraph-orchestration-map.jpg)
- [Actors](./docs/claim-platform-actors.jpg)

Documentation describes the implemented educational baseline. Source code, migrations, and tests are authoritative if a design description differs from current behavior.
