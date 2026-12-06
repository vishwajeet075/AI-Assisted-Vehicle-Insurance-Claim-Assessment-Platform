# Vehicle Claim Portal

Angular 20 customer and staff portal for the educational vehicle-claim assessment project. Customers can register, create and delete draft claims, upload photos and garage estimates, submit claims, and track results. Claims officers and fraud investigators review queued cases through role-protected workflows. Policy, claim-history, public reference, and educational repair data are mock or demonstration data. The backend invokes configurable OpenAI-compatible models and combines them with deterministic graph, pricing, fraud, and settlement logic.

## Requirements

- Node.js 24 or newer
- npm
- FastAPI backend configured and running at `http://127.0.0.1:8000`

## Install and run

From `frontend`:

```powershell
npm install
npm start
```

Open `http://localhost:4200`. In the local environment, the backend CORS configuration accepts `localhost` and `127.0.0.1` on any port.

The API base URL is configured in `src/environments/environment.ts`. Set it to the FastAPI origin if the backend is listening elsewhere. Start the API and configure its MySQL database first; see [`../backend/README.md`](../backend/README.md).

New customer registration and policy upload are paused by default. The page explains that an independent policy-ownership verifier must be configured; existing customers can still sign in. The backend's `create_app(policy_ownership_verifier=...)` injection point accepts a verifier that checks an independent trusted insurer or policyholder source. No such production verifier is included. When one is configured, extracted policy facts still require customer confirmation, and registration supports the three vehicle profiles listed by the API; this is a catalog limitation, not a restriction in the insurance domain.

## Build and tests

```powershell
npm run build
npm test -- --watch=false
```

The UI validates and sends files through the backend upload API. The backend enforces file type, size, claim ownership, and draft-only evidence and claim deletion. Claim submission requires at least one vehicle image and one garage estimate. If a reviewer requests more evidence, the customer adds new evidence and resubmits; this starts a new assessment run while retaining the prior review history.

This is a portfolio learning project, not an insurance decision service. It does not provide real coverage decisions, fraud findings, payments, or binding settlement recommendations. Do not upload real policy or claim documents unless you are authorized to share them with the configured model provider.
