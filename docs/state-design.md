# LangGraph State Design

## 1. Ownership boundaries

`ClaimState` is the typed data contract passed between graph nodes. The implementation in `backend/app/workflow/state.py` is authoritative; this document summarizes it rather than duplicating the full type definitions.

- MySQL domain tables own claims, policies, evidence metadata, workflow summaries, assessments, reviews, and customer-safe timeline events.
- Local evidence storage owns uploaded file bytes. Graph state carries evidence IDs and kinds, never file bytes.
- The MySQL LangGraph checkpointer owns resumable graph snapshots. Graph unit tests use `MemorySaver`.
- `WorkflowService` persists state results and timeline milestones after graph invocation or resume. Persistence and external notification are not graph nodes.
- Persisted agent execution rows capture node attempt metadata. Optional `AGENT_TRACE` output is local diagnostics with best-effort redaction; LangSmith is not integrated.

The customer claim lifecycle is separate from graph `workflow_status` and the internal `route`. Lifecycle values include `draft`, `processing`, `under_review`, `action_required`, `approved`, `rejected`, and `fraud_confirmed`. An approved claim requires a successful settlement calculation. Confirmed fraud is terminal and does not settle. A cleared fraud investigation returns to claims-officer review; it does not approve the claim.

## 2. State sections

The implemented `ClaimState` contains the following groups:

| Group | Fields |
|---|---|
| Identity and graph version | `claim_id`, `customer_id`, `workflow_run_id`, `thread_id`, `graph_version`, `state_schema_version` |
| Claim and evidence input | `policy_number`, optional vehicle identity, `incident_at`, `description`, `evidence_refs`, optional `reported_repair_amount` |
| Workflow control | `workflow_status`, `route`, `route_reasons`, `review_request` |
| Branch results | `intake_result`, `policy_result`, `damage_result`, `estimate_extraction`, `market_estimate`, `claim_history`, `estimate_validation` |
| Decisions and outcomes | `fraud_analysis`, `fraud_result`, `review_decision`, accumulated `review_decisions`, `settlement_result` |
| Diagnostics | accumulated `errors` and `warnings` |

Result types are explicitly declared in `backend/app/workflow/state.py`. Agent results use `succeeded`, `failed`, or `degraded` status as applicable. Estimate comparison distinguishes complete and incomplete comparisons, a configured market range, and the test/demo total path. Fraud analysis findings are separate from the deterministic fraud score. The result types also preserve evidence-risk signals and settlement calculation inputs/outputs.

Do not treat an omitted optional field as a successful result. A failed or unavailable required branch must remain explicit and block automatic approval. The Claim Intake normalizer is the documented exception: if it fails but the original validated description exists, the workflow carries that description forward as a `degraded` result and warning. Optional estimate-summary failures are warnings; deterministic comparison data remains authoritative.

## 3. Parallel writes and merge behavior

After intake, policy verification, damage assessment, estimate extraction, and claim-history retrieval write distinct result keys. The repair-reference estimator runs after policy, damage, and extraction inputs are available when enabled. Estimate validation joins its required inputs; fraud analysis, scoring, and route selection follow.

| Node | Owned result/control keys |
|---|---|
| Submission validation | `workflow_status`, `errors` |
| Claim intake | `intake_result`, `errors` or `warnings` |
| Policy verification | `policy_result`, `errors` |
| Damage assessment | `damage_result`, `errors` |
| Estimate extraction | `estimate_extraction`, `errors` |
| Repair-reference estimation | `market_estimate`, `errors` |
| Claim history | `claim_history`, `errors` |
| Estimate validation | `estimate_validation`, `errors` |
| Fraud analysis | `fraud_analysis`, `errors` |
| Fraud scoring | `fraud_result`, `errors` |
| Route selection | `route`, `route_reasons`, `workflow_status`, `review_request` |
| Human review and decision application | `review_decision`, accumulated `review_decisions`, and review routing/status fields |
| Settlement | `settlement_result`, `workflow_status`, `errors` |

The `errors`, `warnings`, and `review_decisions` fields use append reducers. Parallel branches should continue to write only their unique result key. Do not have parallel nodes update shared lists without an intentional reducer or rely on branch execution order.

## 4. Routing and review state

1. Submission validation either continues to intake or pauses at the review interrupt when required inputs are incomplete.
2. The deterministic router sends eligible low-risk cases to settlement; other cases pause for claims-officer review.
3. AI anomaly findings and high risk scores are signals for claims-officer triage, not a direct fraud determination or investigator assignment.
4. A claims officer may approve when policy and settlement inputs permit, close the claim, request more evidence, or refer it to an investigator.
5. An investigator may confirm fraud, which is terminal, or clear the fraud finding. A cleared case returns to a separate claims-officer decision.
6. Requesting more evidence ends the current run. The API records an evidence baseline; after new evidence is uploaded, resubmission creates a new run while retaining prior review history.

Reviewer identity, role, allowed decision, and current route are validated by the API before graph resume. Review decisions include a reason and evidence snapshot and are persisted in sequence.

## 5. Persistence and resume identifiers

- `claim_id`: stable claim record identifier.
- `workflow_run_id`: one assessment execution; resubmission or explicit retry creates a new run.
- `thread_id`: unique checkpointer key associated with that run and used to resume a human interrupt.
- `graph_version` and `state_schema_version`: compatibility metadata stored with each run.

The production API uses the MySQL checkpointer. The checkpointer owns its internal tables and checkpoint serialization. Do not copy graph snapshots into agent execution logs. Incompatible historical checkpoints are not resumed automatically; start a new run rather than interpreting state with a different schema.

## 6. Privacy and data size

- Keep uploaded bytes and full document contents out of graph state.
- Pass evidence identifiers and bounded extracted facts to nodes.
- Do not log full prompts, raw model responses, or customer-identifying inputs by default.
- Keep customer-visible lifecycle/timeline data separate from staff-only route reasons and fraud findings.
- Optional local tracing is disabled by default; do not enable it in shared or production environments.

## 7. Validation

The focused workflow tests should cover disjoint parallel writes, required-result handling, claim-intake degraded fallback, routing, checkpoint resume, multi-stage review history, evidence resubmission, and the rule that unavailable inputs never create a plausible score or payout. See `backend/tests` for executable behavior and `backend/app/workflow/state.py` for the current typed contract.
