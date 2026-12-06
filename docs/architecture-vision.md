# Architecture Vision

## 1. Purpose

Build an educational Vehicle Insurance Claim Assessment Platform that demonstrates how a backend orchestrates specialized AI and deterministic components in a resumable LangGraph workflow. The insurance scenario is a rich example domain; the system is not intended for insurer deployment or binding decisions.

## 2. Vision statement

Enable a reviewer to follow a customer-submitted claim through evidence intake, parallel specialist analysis, shared-state aggregation, deterministic risk and settlement calculations, conditional routing, role-validated human review, persistence, and an auditable customer timeline.

## 3. Goals

1. Demonstrate a graph-based orchestrator with explicit nodes, edges, conditional routing, parallel execution, and checkpointed pauses.
2. Show clean specialization: models interpret unstructured inputs; deterministic services retrieve mock data and compute repeatable results.
3. Make state evolution and agent handoffs understandable to a developer inspecting a run.
4. Provide a usable Angular and FastAPI application around the graph.
5. Make workflow behavior testable without calling external models by supporting fake model adapters and seeded fixtures.
6. Persist per-node execution status and expose optional local trace output with best-effort redaction. LangSmith is not currently integrated.

## 4. Non-goals

- Real policy administration, insurer integrations, payments, or claim adjudication.
- Legally binding coverage or fraud determinations.
- Actuarial, market-accurate, or geographically accurate repair pricing.
- Production-scale, multi-insurer, regulatory, or commercial-operational readiness.
- Replacing surveyors, investigators, claims officers, or customer support staff.

## 5. Users and learning personas

| Persona | Uses the system to | Learning value |
|---|---|---|
| Customer | Upload a policy PDF, confirm extracted policy facts, submit a claim, provide evidence, and view progress | Evidence intake and customer-safe claim lifecycle |
| Claims officer | Inspect the assessment and provide a review decision | Human-in-the-loop pause and resume |
| Fraud investigator | Inspect educational risk signals and add a review outcome | Conditional escalation and explainable feature aggregation |
| Developer | Inspect graph state, traces, prompts, and tests | LangGraph, agent boundaries, observability, and failure handling |

These are demo roles, not a complete enterprise authorization model.

## 6. Project boundaries and assumptions

- Customer policies are extracted from uploaded PDFs and confirmed by the customer before being saved in MySQL. The application does not authenticate policies with an insurer. Seeded mock policies/history and repair references support demo and staff workflows.
- Policy extraction uses PDF text plus keyword-based context selection; scanned or image-only PDFs use locally rendered page images for visual extraction. It is not vector-database RAG.
- Registration currently accepts only the three vehicle profiles supported by the repair catalog.
- The repair catalog records exact vehicle make/model/year for parts and vehicle class/unit for operations. Public references take priority over clearly labeled educational assumptions.
- Uploaded files are sample inputs. File metadata and references are stored separately from graph state.
- The fraud score is an educational priority indicator, not a fraud probability or a claim rejection mechanism.
- Settlement is a transparent deterministic example, not an insurer payout formula.
- The requested model assignments are retained as intended roles. Provider availability, deployment names, and SDK integration are verified during implementation.
- Model calls can be replaced by deterministic fakes for tests and local development.
- A low-confidence or incomplete result routes to review rather than being represented as a definitive result.

## 7. Quality attributes

| Attribute | Portfolio target |
|---|---|
| Understandability | A reviewer can follow one run from claim submission through final route using the graph and trace |
| Determinism | Mock-data lookups, scoring, routing, and settlement produce repeatable outputs for fixed inputs |
| Testability | Node and routing tests run without live LLM credentials |
| Resumability | A paused human-review run can resume using the same workflow thread |
| Modifiability | Model adapters, prompt versions, and graph nodes can be changed independently |
| Observability | Each run is correlated through application workflow IDs, persisted node audit records, and optional terminal traces with best-effort redaction; LangSmith is not wired in |
| Accessibility | Core portal and review actions have clear status, errors, and keyboard-accessible controls |

## 8. Success criteria

- A seeded claim can complete the graph end-to-end in a local environment.
- Four independent analysis branches can be shown to execute concurrently and merge into distinct state fields.
- A configurable threshold or low-confidence input can route to human review; the workflow can resume with an authorized demo decision.
- Invalid model output, model timeout, missing evidence, and database lookup failure each produce explicit workflow outcomes.
- The same fixture and deterministic adapters produce the same score, route, and settlement.
- Persisted agent execution records capture node status, configured model, attempt, latency, and error metadata without storing raw prompt/response or uploaded-file bytes. No LangSmith run viewer is currently provided.
- A new contributor can use this documentation and the repository README to run the project and locate the relevant tests.

## 9. Architectural principles

1. **Orchestrator-led collaboration:** Nodes communicate through graph state, not hidden direct calls.
2. **Small, typed contracts:** Inputs, outputs, and errors are explicit and validated at node boundaries.
3. **LLM where it adds value:** Use models for extraction, visual interpretation, and bounded narrative analysis; use code for lookup, arithmetic, and routing.
4. **Evidence before conclusions:** Preserve source references and uncertainty alongside extracted values.
5. **Explicit partial failure:** A missing branch result is represented as unavailable or failed, never silently defaulted to a successful value.
6. **Replayable learning:** Version prompts and graph behavior; use fixtures and fake models to make tests repeatable.
7. **Simple before scalable:** Start with a modular FastAPI application and an in-process LangGraph execution; add a worker and queue only for real asynchronous scale.

## 10. Implemented decisions and remaining production work

| Topic | Baseline decision | Verification / follow-up |
|---|---|---|
| Orchestration | Implemented LangGraph `StateGraph`, typed state, parallel branches, conditional routing, and review interrupt/resume | Preserve compatibility when graph/state versions change |
| Parallelism | Policy, damage, estimate extraction, and history branches fan out after intake; deterministic repair-reference estimation joins before estimate validation | Add measured concurrency/load testing before scaling |
| Human review | Claims officers review routed cases; they may request evidence, close, approve when policy/estimate inputs allow, or refer to an investigator. Cleared investigations return to officer review. | Insurer-grade authority and operational controls are out of scope |
| Persistence | MySQL stores domain data, workflow summaries, review/timeline/audit rows; the MySQL checkpointer stores graph snapshots | Verify durability, backup, concurrency, and supported MySQL versions for deployment |
| Model layer | Configurable OpenAI-compatible provider adapters; policy PDF extraction has text and visual-OCR paths | Validate provider contracts, data-processing terms, and privacy controls before real data use |
| Background execution | The API process currently awaits graph execution synchronously | Add a durable queue and worker before production or long-running traffic |
| Observability | Persisted node audit rows and optional terminal trace events with best-effort redaction | LangSmith integration is not implemented |
| Evidence storage | Local filesystem with metadata and content validation | Add durable object storage, malware scanning, retention, and access controls before production |

## 11. Dependencies between documentation and implementation

Implement in the order described in the [High-Level Design](./high-level-design.md) and keep the [LangGraph Workflow](./langgraph-workflow.md), [State Design](./state-design.md), [Agent Design](./agent-design.md), and [Database ER Diagram](./database-er-diagram.md) aligned as contracts evolve.
