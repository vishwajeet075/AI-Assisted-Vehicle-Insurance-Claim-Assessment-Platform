# Backend

The backend contains the FastAPI scaffold, MySQL persistence foundation, authentication/RBAC, claim lifecycle API, local evidence upload/storage, and a LangGraph workflow with OpenAI-compatible claim, image, estimate-document, policy, and fraud analysis.

## Requirements

- Python 3.12
- MySQL 8.0.19 or newer for the LangGraph MySQL checkpointer
- PowerShell on Windows

The project workspace is stored under OneDrive. To avoid syncing generated environment files, create the virtual environment under the local Windows profile rather than inside the workspace.

## Create and install the local environment

Run these commands from the repository root:

```powershell
py -3.12 -m venv "$env:LOCALAPPDATA\venvs\vehicle-claim-assessment-api"
& "$env:LOCALAPPDATA\venvs\vehicle-claim-assessment-api\Scripts\python.exe" -m pip install --upgrade pip
& "$env:LOCALAPPDATA\venvs\vehicle-claim-assessment-api\Scripts\python.exe" -m pip install -e ".\backend[dev]"
if (-not (Test-Path .\backend\.env)) { Copy-Item .\backend\.env.example .\backend\.env }
```

`.env` is local configuration and must not be committed. The database URL may be omitted to start non-workflow routes, but is required for migrations, seeding, readiness, and claim assessment. When configured, the database must be reachable during app startup so the LangGraph checkpointer can initialize.

## Configure local MySQL

1. Create a local database if you do not already have one:

   ```sql
   CREATE DATABASE vehicle_claim_assessment CHARACTER SET utf8mb4;
   ```

2. Uncomment `APP_DATABASE_URL` in `backend\.env` and replace the username and password. URL-encode special characters in the password. Example format:

   ```text
   mysql+asyncmy://username:encoded-password@127.0.0.1:3306/vehicle_claim_assessment
   ```

3. Generate a signing secret and add it as `APP_JWT_SECRET` in `backend\.env`:

   ```powershell
   py -c "import secrets; print(secrets.token_urlsafe(48))"
   ```

   The secret must be at least 32 characters and must not be committed.

4. Evidence files are stored under `backend\data\evidence` by default. Override this with `APP_EVIDENCE_STORAGE_PATH` when you need a different local or mounted-container directory. The generated evidence directory is ignored by Git.

5. In the local environment, CORS allows HTTP origins on any port for `localhost` and `127.0.0.1`, which supports Angular dev servers that choose a dynamic port. Other origins must be listed in the comma-separated `APP_CORS_ALLOWED_ORIGINS` setting; wildcard origins are rejected. Do not use the local-origin regex for production deployments.

6. Apply the schema and seed the repeatable educational fixtures:

   ```powershell
   & "$env:LOCALAPPDATA\venvs\vehicle-claim-assessment-api\Scripts\python.exe" -m alembic -c .\backend\alembic.ini upgrade head
   & "$env:LOCALAPPDATA\venvs\vehicle-claim-assessment-api\Scripts\python.exe" -m app.db.seed
   ```

The seed creates a non-login demo customer (`demo.customer@example.test`), mock policies `POL001`-`POL003`, two claim-history rows, and a repair catalog for the three demo vehicles. It retains 26 public genuine/OEM references from CarDekho, whose pages describe the prices as last-recorded, and adds clearly labeled illustrative assumptions to fill missing part and operation scopes. Educational estimates have no fabricated source URL and are explicitly marked as assumptions, not verified market quotes. Re-running the seed upgrades the old v1 references to v2 and is repeatable. The seeded customer has no password hash and cannot log in.

Create privileged demo users interactively; the command prompts for a password and stores only an Argon2 hash:

```powershell
& "$env:LOCALAPPDATA\venvs\vehicle-claim-assessment-api\Scripts\python.exe" -m app.auth.bootstrap_user --email officer@example.com --role claims_officer
```

Allowed bootstrap roles are `claims_officer`, `fraud_investigator`, and `admin`. Public registration always creates a `customer`; the caller cannot choose or elevate their role.

| Role | Intended demo permission |
|---|---|
| Customer | Register, log in, view own profile, create and delete own drafts, upload evidence, and submit complete claims |
| Claims officer | Access and inspect manual-review queue items |
| Fraud investigator | Access and adjudicate fraud-investigation queue items |
| Admin | View all claims in the staff workspace and bootstrap privileged accounts |

Use the reusable dependency on role-specific routes, for example `Depends(require_roles(Role.CLAIMS_OFFICER, Role.ADMIN))`. Claim lifecycle and assessment-review routes are implemented; other administrative business routes remain future work.

## Claim and evidence endpoints

- `POST /claims` - create a draft claim using a policy owned by the authenticated customer.
- `GET /claims` - return the authenticated customer's paginated claim list; staff access is denied.
- `GET /claims/review-queue` - return current role-specific work plus claims personally reviewed by the signed-in staff member; admins can see all claims.
- `GET /claims/{claim_id}` - retrieve an owned customer claim, an active staff assignment, a claim the staff member previously reviewed, or any claim for admins; inaccessible claims return `404`.
- `GET /claims/{claim_id}/assessment` - retrieve the latest assessment, ordered review history across assessment runs, and evidence-request/resubmission eligibility. Staff also receive the internal AI assessment summary; customers do not.
- `DELETE /claims/{claim_id}` - permanently delete an owned draft and its uploaded evidence; submitted claims return `409`.
- `GET /policies/mine` - list the authenticated customer's mock policies for claim creation.
- `GET /policies/demo-vehicles` - list supported vehicle profiles for the educational catalog.
- `POST /claims/{claim_id}/images` - upload a JPEG, PNG, or WebP vehicle image (maximum 10 MiB) to a draft or in response to an open evidence request.
- `POST /claims/{claim_id}/documents` - upload a PDF or image document (maximum 20 MiB) to a draft or in response to an open evidence request; `document_type` is `garage_estimate` by default or `other`.
- `GET /claims/{claim_id}/evidence` - list the authorized claim's image and document metadata.
- `GET /claims/{claim_id}/images/{evidence_id}/content` and `GET /claims/{claim_id}/documents/{evidence_id}/content` - retrieve authorized evidence bytes inline with the validated MIME type.
- `DELETE /claims/{claim_id}/images/{evidence_id}` and `DELETE /claims/{claim_id}/documents/{evidence_id}` - remove evidence from an owned draft claim.
- `POST /claims/{claim_id}/submit` - transition an owned draft to `processing`, then start LangGraph after at least one image and one `garage_estimate` are uploaded; repeated submission returns `409`.
- `POST /claims/{claim_id}/resubmit` - start a new assessment run after an open evidence request and at least one newly uploaded evidence item; the previous run's review history remains available.
- `POST /claims/{claim_id}/assessment/review` - resume a paused graph with a route- and role-validated decision; claims officers can refer a claim to fraud, investigators can confirm or rule out fraud, and claims officers make the final coverage decision.

Draft deletion is available only to the owning customer. Evidence files are removed from local storage with the claim; if metadata deletion fails, the service attempts to restore the files. Additional evidence uploads are enabled only while the claim has an open `request_more_evidence` decision. The request reason is shown in the customer's claim detail as an in-app notification; no email or SMS is sent.

In local educational mode, `POST /auth/policy-extract` and `POST /auth/register` accept customer-confirmed policy facts without independently authenticating ownership. Such policies are stored as `customer_confirmed`; local claim assessment treats them as eligible when the policy's other deterministic conditions pass. The registration page warns users to submit synthetic data only. Test and production modes return `503` without an independent verifier. `create_app(policy_ownership_verifier=...)` is the verifier injection point; a verifier must consult an independent trusted insurer or policyholder source. No production verifier is included or wired by default. Text is retrieved from PDFs when available; scanned or image-only PDFs use locally rendered page images and multimodal extraction with `APP_POLICY_EXTRACTION_MODEL` (default `gemini-2.5-flash-lite`), and customers review and confirm extracted fields. Registration accepts only the three vehicle make/model/year combinations represented by the current repair catalog. A policy is marked `independently_verified` only after the injected verifier approves it. Customer-confirmed and legacy policy records remain ineligible outside local demo mode. Claim creation enforces customer-scoped policy access but does not authenticate policy ownership with an insurer. Uploads are allowed only for a customer's own draft claim or as a response to an open evidence request. Validation checks the detected file signature, extension, declared MIME type, non-empty content, and size; the original filename is never used as a storage path. Uploaded bytes are written atomically to local evidence storage, while MySQL stores the opaque object key, MIME type, SHA-256 checksum, byte size, and processing status. Duplicate content of the same evidence category on a claim returns `409`.

Claim creation accepts an optional garage estimate amount for cross-checking. The uploaded garage estimate PDF/image is the source used by the document extraction agent; the manual amount is never substituted for document extraction in the provider-backed workflow. When multiple garage estimates exist, the newest one is used for the current assessment while older evidence remains available for audit. Estimate Extraction, Claim Intake, Damage Assessment, Policy Interpretation, Estimate Validation summary, and Fraud Analysis use separately configured models through the OpenAI-compatible platform. Repair pricing is deterministic and does not call an LLM or Tavily at claim time. PDF pages are rendered locally and, along with uploaded estimate images, sent as multimodal evidence to `APP_ESTIMATE_EXTRACTION_MODEL` (default `gemini-2.5-flash`). The selected estimate has a six-page limit; unreadable, unsupported, or oversized documents fail explicitly and require staff recovery/review. Extracted line items are schema-validated and persisted. Estimate extraction accepts numeric confidence scores in the 0-1 or 0-100 range, percent strings, and high/medium/low labels (normalized to 0.9/0.5/0.2); unrecognized values remain invalid. Confidence below 0.70, a line-item total differing from the extracted document total by more than INR 1, or a mismatch with the optional manually entered amount routes the claim to manual review. Policy eligibility, dates, limits, vehicle identity, and deductible values come from the customer-scoped MySQL policy record. Own-vehicle damage approval requires an active policy, an incident date inside the policy period, and a recognized own-damage or comprehensive coverage type; missing or third-party-only coverage fails closed. Future incident dates are rejected by the API. Claim history includes customer-scoped mock history and prior resolved platform claims, excluding the current and unresolved claims. Damage assessment and estimate extraction share a canonical part taxonomy. The deterministic estimator prices only garage-listed line items: parts require exact make/model/year; published references take priority, and illustrative fixtures fill uncovered demo scopes. Labor and operations use class-level references with units. Each reference identifies its origin; illustrative assumptions are not displayed as public sources or market facts. Detailed staff findings include a collapsed per-line comparison with reference ranges; tax and discount are clearly marked as not independently priced. Missing, unsupported, or unmapped scopes still require human review. A complete, within-range reference comparison can proceed to automated approval when all other checks pass; incomplete comparisons and out-of-range estimates require manual review. Catalog ranges are advisory, and price deviation alone never routes a claim to fraud investigation. The demo risk score uses a 40% historical-claim-frequency component and a 60% cross-evidence-anomaly component, with a higher score floor only when multiple independent evidence-risk signals corroborate. Image uncertainty and policy eligibility flags route cases for review but do not increase that score; the score is not a calibrated fraud probability. Settlement remains deterministic and uses the reported garage estimate after an automated approval or authorized staff approval, subject to the policy limit and deductible.

Claim status is the customer-facing lifecycle, separate from the workflow run status and AI route. New submissions move from `draft` to `processing`; graph results map to `under_review`, `action_required`, `approved`, `rejected`, or `fraud_confirmed`. A completed workflow is only shown as `approved` when settlement succeeded. A fraud investigator's `fraud_confirmed` decision is terminal and skips settlement. A `not_fraud` decision changes the route to `fraud_cleared_review` and pauses for a separate claims-officer decision; it never approves or settles the claim by itself. When a claims officer requests more evidence, the claim becomes `action_required`; the customer sees the review reason, can add evidence, and can resubmit only after at least one new evidence item has been added. Resubmission starts a new workflow run and preserves prior review history. Workflow execution failures remain `under_review`; claims officers can retry a failed run, and the original run remains in the audit history. The legacy `status=submitted` list filter remains as an alias for all non-draft claims; newly persisted claims use the lifecycle statuses. The request is an in-app portal notice only; external notifications are not configured.

Open staff work is shared by role and not assigned to a named reviewer; each staff member also sees claims they personally handled in their work history. All AI-routed cases first go to claims-officer triage. The officer can approve, reject, request more evidence, or refer a claim to the fraud queue. Investigators can access only active referrals and cases they previously handled; their `fraud_confirmed` or `not_fraud` finding is audited, and a cleared case returns to claims-officer review for a separate final coverage decision. Fraud findings never approve or settle the claim. Staff detail and evidence access follow these same assignment/history rules. Decision options are validated against both the caller's role and the current route.

Apply Alembic migrations through `head` before running the current workflow; migration identifiers and ordering can change, so do not stop at an older numbered revision. `agent_execution_logs` records instrumented agent/data-access node calls, including deterministic catalog estimation. It deliberately excludes raw prompts, model output, and uploaded image/document bytes. Catalog source URLs and references are public pricing provenance, not uploaded claim evidence.
Damage Assessment and Estimate Extraction share the canonical part taxonomy in code, including supported small components such as reflectors, garnish, clips, and brackets. The knowledge-base table is used for pricing only; it does not define which parts the vision model may detect.
The configured workflow compares the extracted garage invoice against references for only the garage-listed repair lines. Vehicle part prices require an exact make/model/year match; public OEM/aftermarket references take priority, while missing demo scopes can use explicitly labeled educational assumptions. Operation costs use class-level references with explicit units. Missing, incomplete, or invalid references leave the overall range unset and require manual review, while independent fraud signals can still be scored. A complete range inside which the reported estimate falls no longer forces a manual review by itself; an estimate outside the range remains reviewable by a human. The unconfigured test/demo graph retains its `demo_total` path. Settlement remains separate from the reference range and uses the reported garage-estimate total after an automated or authorized claims-officer approval, capped at the policy limit and reduced by the deductible. The recommendation is not a payment instruction. Zero-depreciation is stored and shown from the policy but is not applied in this simplified formula; no insurer-specific depreciation, salvage, co-pay, or disbursement rule is modeled.

The current checkpointer package documents an incompatibility with MySQL 9.6.0 and newer because of a removed MD5 function. Use a compatible MySQL version until that package adds a migration path.

Configure the shared provider using `APP_LLM_API_KEY` and `APP_LLM_BASE_URL`, with separate model variables for Claim Intake, Damage Assessment, Estimate Extraction, Policy Interpretation, Estimate Validation, and Fraud Analysis. There is no pricing model or Tavily requirement in the claim path. Claim Intake sends the customer-provided incident description and canonicalizes descriptive collision labels such as `frontal collision` to the required `collision` category. A truncated intake response (`finish_reason=length`) gets one retry with a larger output budget. If intake still fails but the submitted description is present, the graph records the failed execution and uses the original description as a degraded, non-blocking fallback; it does not invent an accident type. Damage Assessment sends the description and uploaded vehicle images using OpenAI-compatible multimodal chat content; Estimate Extraction sends the garage-estimate document as rendered page images and extracts bounded structured line items. Policy Interpretation receives customer-scoped policy facts and produces a bounded summary; deterministic rules decide eligibility and the model cannot override policy dates or coverage limits. If the policy-summary model is unavailable or returns invalid output, the workflow uses a clearly labeled factual summary from the stored policy record while preserving deterministic eligibility; failures to load or validate the policy record still fail closed. Estimate Validation sends only deterministic comparison values and may summarize them; it cannot change amounts or variance. Fraud Analysis is restricted to fixed anomaly codes grounded in cross-evidence inconsistencies. A description/damage mismatch is retained only when the customer explicitly denies damage to a part detected in the image; severity, low-speed wording, drivability, and absence of injuries are not evidence of contradiction. The model does not decide the score or route. Optional summary failures are recorded as warnings and do not invalidate successful deterministic calculations. Other required-agent failures continue to route claims for review, and unavailable risk-score reasons identify which required signal failed. Keep the real API key in the ignored local `.env` file and never commit it.

For local debugging, `APP_AGENT_TRACE_ENABLED=true` emits structured `AGENT_TRACE` events to the backend terminal. Payload fields and content are redacted on a best-effort basis; trace output is not a comprehensive privacy or production logging control. Keep tracing disabled outside isolated local development and never use real policy or claim data with this demo. Image events retain only non-content metadata and never log base64 image bytes.

The local adapter does not perform malware scanning or full PDF/image decoding. It is an educational upload boundary; replace it with a durable object-storage adapter and additional scanning before any real deployment.

## Authentication endpoints

- `POST /auth/policy-extract` - validate and extract a policy PDF (maximum 20 MiB and 12 pages); returns extracted facts and the extraction method.
- `POST /auth/register` - create a customer account and confirmed policy from a prior policy-extraction document; password must be 12-128 characters; returns a short-lived access token.
- `POST /auth/login` - authenticate and return an access token.
- `GET /auth/me` - return the current active user's profile; requires `Authorization: Bearer <token>`.

The reusable `require_roles(...)` dependency supports role-protected endpoints and is applied to customer claim creation, customer claim lists, evidence upload, submission, the staff review queue, and assessment review. Staff claim and evidence access is further scoped to the caller's current review route; administrators can inspect all claims. User roles are reloaded from MySQL on each authenticated request, so role changes and deactivation take effect without waiting for token expiry.

The `/health/ready` endpoint checks database connectivity. It returns `503` until `APP_DATABASE_URL` is configured and the database is reachable. `/health` remains a process liveness check.

In local mode, customer registration can proceed after PDF extraction and confirmation; scanned PDFs fall back to rendered page images for OCR-style visual extraction. The policy's make, model, and year flow into claim assessment. Local demo policies are explicitly `customer_confirmed`, not independently verified. In test and production modes, an independent verifier must be passed to `create_app(policy_ownership_verifier=...)`; existing policy records are not backfilled or upgraded automatically.

The assessment shown in the portal is an educational routing recommendation, not a fraud probability or an insurer decision. Local mode assumes customer-confirmed policy details are correct for demonstration and does not prove ownership; test and production modes fail closed without an independent verifier. The graph currently runs in the request process; move model-backed or long-running work to a worker/queue before production use.

## Persistence tests

The persistence tests use an isolated in-memory SQLite database and synthetic records; they do not connect to or modify your local MySQL database. The MySQL DDL can be reviewed without a database connection with:

```powershell
$env:APP_DATABASE_URL = "mysql+asyncmy://example:example@127.0.0.1:3306/example"
& "$env:LOCALAPPDATA\venvs\vehicle-claim-assessment-api\Scripts\python.exe" -m alembic -c .\backend\alembic.ini upgrade head --sql
Remove-Item Env:APP_DATABASE_URL
```

After backing up your local database, apply pending schema changes from `backend` with:

```powershell
& "$env:LOCALAPPDATA\venvs\vehicle-claim-assessment-api\Scripts\python.exe" -m alembic -c .\alembic.ini upgrade head
```

This includes migrations `0011_repair_price_references` and `0012_educational_repair_estimates` for the versioned repair catalog and clearly labeled educational fixture ranges. Migration `0005` onward also adds workflow, review, resubmission, and staff-summary persistence.

## Run the API

From `backend`:

```powershell
& "$env:LOCALAPPDATA\venvs\vehicle-claim-assessment-api\Scripts\python.exe" -m uvicorn app.main:app --reload
```

- Health check: `http://127.0.0.1:8000/health`
- Interactive API docs: `http://127.0.0.1:8000/docs`

`/health` is a liveness check. `/health/ready` checks MySQL connectivity and returns `503` until the database URL is configured and reachable.

## Run checks

```powershell
Set-Location .\backend
& "$env:LOCALAPPDATA\venvs\vehicle-claim-assessment-api\Scripts\python.exe" -m pytest
& "$env:LOCALAPPDATA\venvs\vehicle-claim-assessment-api\Scripts\python.exe" -m ruff check app tests migrations
```
