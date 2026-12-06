# LangGraph Workflow Design

## 1. Purpose

This document defines the graph as the central workflow coordinator. Nodes produce bounded results; edges control execution. Agents do not call each other directly.

## 1.1 Implemented workflow

The current backend implementation lives in `backend/app/workflow/`. It runs Claim Intake, Damage Assessment, Policy Interpretation, Estimate Validation summary, and Fraud Analysis through separately configured models on the OpenAI-compatible chat-completions API. Claim history and the repair-cost catalog are loaded from MySQL; eligibility, amount comparison, risk scoring, settlement, and routing remain deterministic. LangGraph state is checkpointed in MySQL:

- The graph validates the description and required image/garage-estimate references before analysis. Incomplete submissions pause for staff review; ordinary missing-input cases are not mislabeled `failed_validation`.
- Intake runs first; customer-scoped policy interpretation, vision-based damage assessment, estimate extraction, and claim-history lookup then run as parallel branches.
- Policy dates, status, limits, and deductible are loaded from MySQL. Eligibility is calculated by deterministic rules; the model only summarizes the verified policy facts and cannot override that result.
- Damage Assessment loads image content from local evidence storage for the provider request. Binary image data is not added to checkpoint state or trace output.
- Estimate validation receives the extracted garage-estimate lines and uses the deterministic repair knowledge base. Only garage-listed scopes are priced. Exact vehicle make/model/year is required for parts; operation scopes require a supported vehicle class and unit. Public references take priority, and seeded educational fixture ranges are used only as explicitly labeled assumptions.
- Estimate extraction also captures vehicle identity explicitly printed on the estimate. The workflow compares it with the policy vehicle and checks whether extracted line totals reconcile with the document total.
- Before provider-backed Damage Assessment and Estimate Extraction run, the graph loads the active catalog scope keys. A defensive normalization layer canonicalizes synonyms and restricts extracted/detected parts to the shared taxonomy.
- Cross-evidence comparison is separate: estimate-listed parts missing from vision and vision-detected parts missing from the estimate are reported for review but do not change the price scope. A single unconfirmed part or a price outside a complete advisory range does not establish fraud.
- Claim history counts customer-scoped MySQL rows. Fraud analysis can produce only fixed anomaly indicators from cross-evidence mismatches; risk scoring and routing remain deterministic. Corroborated estimate/document inconsistencies can activate the educational high-risk review floor; the claim still waits with the claims officer, who decides whether evidence supports referral to a fraud investigator.
- Low-risk eligible claims reach the demo settlement node. Other outcomes pause at a human-review interrupt and can be resumed with a role- and route-validated reviewer decision.
- Agent adapters return a failed result or raise `AgentExecutionError` for handled failures; the graph records them and routes incomplete analysis to review. Claim Intake and Estimate Validation summary may retry truncated provider responses with a larger output budget; there is no general graph retry.
- `POST /claims/{claim_id}/submit` starts a workflow run and executes it through LangGraph in the API process. The API exposes the latest run summary and a role-protected reviewer decision endpoint.
- `workflow_runs` stores application-level run metadata; `AsyncMySaver` stores resumable graph checkpoints in MySQL. Checkpointer tables are set up when the API starts.
- Claim timeline milestones are persisted separately from graph state so customer and staff views can show the full claim journey across workflow runs. Customer responses use safe milestone copy and omit staff comments, route reasons, and fraud indicators; staff responses retain review details.
- Review queues support actionable, handled, and all-workspace buckets. Handled work is scoped to the current reviewer, and only administrators can browse all claims.
- A completed assessment may include the deterministic settlement breakdown. This is a recommended payout, not a payment or disbursement record.
- `APP_AGENT_TRACE_ENABLED=true` emits optional local trace metadata. Redaction is best-effort, not a production privacy control; keep tracing disabled outside isolated local development.
- Tests use `MemorySaver`, fake provider adapters, and synthetic database rows; no test makes a provider call. PDF and image estimate evidence is parsed by the provider-backed extraction adapter in the configured workflow. API/service code persists workflow outcomes and sends safe customer-facing in-app timeline data; external email/SMS delivery and LangSmith integration are not implemented.

The topology and routing sections below document the implemented graph and the reviewer transitions added by the working API.

## 2. Workflow topology

<!-- mermaid-checked: no \n, no em-dash/en-dash, no {} in labels, subgraphs are id["label"], arrows are -->|"label"|, all subgraphs closed by end, ids unique -->
```mermaid
flowchart TD
    subgraph Entry["Claim entry"]
        wStart(("Start"))
        wValidate["Validate submission"]
        wIntake["Claim intake"]
    end
    subgraph Parallel["Parallel analysis"]
        wPolicy["Policy lookup"]
        wDamage["Damage assessment"]
        wExtract["Estimate extraction"]
        wHistory["Claim history lookup"]
    end
    subgraph Combine["Combine and decide"]
        wMarket["Repair knowledge base"]
        wEstimate["Estimate validation"]
        wFraudSignals["Fraud signal analysis"]
        wScore["Deterministic risk score"]
        wRoute["Route by rules"]
    end
    subgraph Human["Human in the loop"]
        wPause["Interrupt for review"]
        wResume["Apply review decision"]
    end
    subgraph Complete["Completion"]
        wSettlement["Settlement calculation"]
        wEnd(("End"))
    end

    wStart --> wValidate
    wValidate -->|"complete"| wIntake
    wValidate -->|"needs staff review"| wPause
    wIntake --> wPolicy
    wIntake --> wDamage
    wIntake --> wExtract
    wIntake --> wHistory
    wPolicy --> wMarket
    wDamage --> wMarket
    wExtract --> wMarket
    wMarket --> wEstimate
    wEstimate --> wFraudSignals
    wHistory --> wFraudSignals
    wPolicy --> wFraudSignals
    wDamage --> wFraudSignals
    wFraudSignals --> wScore --> wRoute
    wRoute -->|"review required"| wPause
    wRoute -->|"score below 30 and eligible"| wSettlement
    wPause -->|"validated decision"| wResume
    wResume -->|"approve and eligible"| wSettlement
    wResume -->|"refer or clear investigation"| wPause
    wResume -->|"request evidence, close, or confirm fraud"| wEnd
    wSettlement --> wEnd

    classDef entry fill:#DBEAFE,stroke:#2563EB,color:#0F172A
    classDef parallel fill:#EDE9FE,stroke:#7C3AED,color:#0F172A
    classDef deterministic fill:#CCFBF1,stroke:#0F766E,color:#0F172A
    classDef review fill:#FEF3C7,stroke:#D97706,color:#0F172A
    classDef complete fill:#E2E8F0,stroke:#475569,color:#0F172A
    class wStart,wValidate,wIntake entry
    class wPolicy,wDamage,wExtract,wHistory,wFraudSignals parallel
    class wMarket,wEstimate,wScore,wRoute,wSettlement deterministic
    class wPause,wResume review
    class wEnd complete
```

The graph launches independent policy, damage, estimate-extraction, and history nodes after intake. The configured repair-reference node follows policy, damage, and extraction; estimate validation joins the required branches. Each branch writes its own state key. The API service persists results and timeline events around graph invocation; persistence and notification are not graph nodes.

## 3. Node catalog and dependency order

| Node | Type | Reads | Writes | Depends on |
|---|---|---|---|---|
| `validate_submission` | Deterministic | claim reference, evidence metadata | validation result, errors, workflow status | Start |
| `claim_intake` | LLM-assisted | description, document references, extracted text | normalized incident facts | Validation |
| `policy_verification` | Deterministic | policy number and incident date | policy result | Intake |
| `damage_assessment` | Vision LLM | image references and vehicle context | damage result | Intake |
| `estimate_extraction` | LLM-assisted | estimate document reference | normalized estimate lines | Intake |
| `claim_history` | Deterministic | customer ID | history result | Intake |
| `market_repair_estimation` | Deterministic | vehicle identity, extracted garage line items, repair-price references | reference range, coverage, sources, uncovered scopes | Policy, damage, extraction |
| `estimate_validation` | Deterministic | garage extraction, market-estimate result, damage parts | like-for-like comparison or incomplete status | Damage, extraction, market estimation |
| `fraud_analysis` | LLM-assisted | estimate validation and cross-evidence facts | fixed anomaly indicators | Estimate validation |
| `fraud_scoring` | Deterministic | anomaly findings and normalized feature values | score, category, reasons | Fraud analysis |
| `route_claim` | Deterministic | policy result, confidence, fraud score, errors | route, route reason | Fraud scoring |
| `human_review` | Interrupt/resume | review packet | reviewer decision | Review route |
| `apply_review_decision` | Deterministic | reviewer response | next action, updated status | Human review resume |
| `settlement_calculation` | Deterministic | policy result and approved estimate | settlement result | Eligible route or review decision |

## 4. Routing rules

Routing order is implemented as follows:

1. Incomplete submission or missing required evidence routes to the staff-review interrupt. `failed_validation` is reserved for an actual validation failure, not ordinary missing evidence.
2. Blocking node errors, missing required results, estimate line reconciliation problems, low damage confidence, policy ineligibility, or incomplete estimate coverage add review reasons.
3. An incomplete reference range is never treated as a complete comparison. It routes to `manual_review` and does not add fraud.
4. A complete `market_range` remains advisory. The garage estimate being outside the range adds a review reason but does not itself trigger fraud or payout changes.
5. Anomaly indicators or a fraud score above 70 are flags for claims-officer triage; only a claims officer can refer the claim to an investigator. The score is not a fraud probability.
6. A fraud score from 30 through 70 routes to manual review.
7. If no review reason exists and the fraud score is below 30, the graph routes to auto-approval and the deterministic settlement node.
8. Claims-officer decisions may approve, close/decline, request evidence, or refer fraud. Investigator decisions may confirm fraud or clear fraud for a separate claims-officer decision.

These are sample routing thresholds, not calibrated fraud probabilities. The review decision is a workflow input, not a claim of real-world authority.

## 5. Parallel execution and fan-in

- Run policy lookup, damage assessment, estimate extraction, and claim-history lookup concurrently after intake.
- Use separate output fields (`policy_result`, `damage_result`, `estimate_extraction`, `claim_history`) as fan-in results.
- Do not let multiple branches append to a shared unstructured `messages` list unless a reducer and deterministic ordering are deliberately defined.
- Use a join/next node only after the required branch updates are available.
- The current damage adapter submits the claim's image evidence through one bounded model request; it does not create one dynamic `Send` task per image.
- Required result absence remains explicit and routes to review; do not interpret an omitted optional field as successful analysis.

## 6. Retry and failure policy

| Failure class | Retry behavior | After retry budget |
|---|---|---|
| Truncated Claim Intake or Estimate Validation summary response | One retry with a larger output budget | Intake may use the original description as a degraded result; optional estimate summary failure is a warning |
| Other provider error or invalid structured output | No general graph retry | Record the node failure; required analysis failures route to review |

The workflow does not implement a general exponential-backoff or whole-graph retry policy. Workflow failures remain visible to staff; retrying a failed run is handled by the API as a new run, preserving the original run history.

## 7. Human review lifecycle

1. `route_claim` writes `review_required`, `review_type`, and a concise `review_packet`.
2. The graph reaches an interrupt and checkpoints the current state under the run's `thread_id`.
3. API exposes a role-appropriate review task. Staff detail includes assessment findings and route reasons; customer detail uses a safe timeline and does not expose internal fraud indicators or reviewer comments.
4. Reviewer submits a route- and role-validated decision plus a required reason.
5. API persists the review and evidence snapshot, then resumes the graph with the same `thread_id`.
6. `apply_review_decision` applies the validated response and routes to settlement, another review stage, or an end state. Requesting evidence ends the current run; resubmission starts a new run.
7. The final state preserves both the original automated recommendation and the human-selected path.

Use LangGraph's interrupt/resume mechanism and a durable checkpointer. Do not emulate a pause by keeping a Python request open.

## 8. Checkpointing, idempotency, and versioning

- `claim_id` is the domain identifier; `workflow_run_id` is one attempt; `thread_id` is the stable checkpoint conversation/run key.
- Start a new `workflow_run_id` for a deliberate re-assessment. Do not overwrite the old graph's audit trail.
- Persist after node/superstep progress and before a human pause.
- Store `graph_version`, state schema version, prompt versions, and model metadata in run/node logs.
- If graph shape changes, define a migration or resume-compatibility policy. For the portfolio baseline, do not resume old checkpoints across incompatible graph versions; mark them for restart with a new run.
- Use idempotent result persistence so a repeat execution or API retry does not create duplicate fraud or settlement rows.

## 9. Source of truth

The compiled graph and conditional transitions are implemented in `backend/app/workflow/graph.py`. API invocation, persistence, lifecycle transitions, and customer-safe timeline events are implemented in `backend/app/workflow/service.py` and the claims API. Update this document alongside those files when graph topology or routing changes.

The graph should be created through a dependency-injected factory so model adapters, repositories, checkpointer, and test fakes are explicit.

## 10. Test plan for the graph

- Happy path: low score, complete evidence, eligible mock policy -> settlement.
- Review path: medium score -> interrupt -> resume -> settlement.
- Investigator path: high score -> investigator review interrupt.
- Missing/low-confidence evidence -> review independent of score.
- One parallel node transiently fails -> bounded retry and visible final state.
- Invalid model JSON -> validation failure, not success-shaped output.
- Duplicate execution/replay -> one persisted result per run/node.
- Resume with unknown `thread_id` or invalid reviewer payload -> explicit API error.
- Assert state keys, transitions, route reason, and final status; do not test only node call counts.
