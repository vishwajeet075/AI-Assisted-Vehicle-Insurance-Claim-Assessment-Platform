# Claimwise Angular Frontend

Angular 20 role-isolated web portal (Tailwind CSS + Angular Material) for policyholders, claims officers, fraud investigators, and admins.

## Portals & Features

- **Customer Portal (`/register`, `/policies`, `/claims`, `/claims/new`, `/claims/:id`):**
  - 3-step Insurer-Verified Registration with Policy PDF AI prefill and multi-vehicle management under `/policies`.
  - Claim intake with **Live In-App Camera Capture** (auto-approval eligible provenance) or gallery upload, plus Garage Estimate PDF attachment (optional manual repair amount).
  - Non-blocking claim submission (`202 Accepted`) transitioning to a reactive live assessment progress tracker, plain-language milestones, resubmission on `needs_input`, and **Settlement Advice PDF** download.
- **Staff Portal (`/review-queue`, `/claims/:id`, `/analytics`):**
  - 4-bucket triage queue (`Actionable`, `Auto-approved`, `Handled`, `All`) with severity filters and approval-gate badges.
  - Staff Case Workspace featuring Officer Decision Brief, EXIF/PDF/dHash forensics, IMT tariff RAG excerpts, repair catalog line checks, ReAct investigator trace, partial-failure Retry button, and the interactive **Case Copilot** drawer.
  - **AI & Ops Analytics (`/analytics`):** Straight-through processing rate, risk tiers, claimed vs saved exposure, top anomaly triggers, and per-node LangGraph P95 latency.

## Local Run & Checks

```powershell
cd frontend
npm install
npm start
```

Production build and Karma unit test suite:

```powershell
cd frontend
npm run build
npx ng test --watch=false --browsers=ChromeHeadless
```
