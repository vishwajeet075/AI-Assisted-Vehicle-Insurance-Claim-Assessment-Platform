# High-Level Design

## 1. Scope

This document defines the application boundary and the main runtime components for the educational project. It assumes mock business data and does not model production insurance integrations.

## 2. System context

<!-- mermaid-checked: no \n, no em-dash/en-dash, no {} in labels, subgraphs are id["label"], arrows are -->|"label"|, all subgraphs closed by end, ids unique -->
```mermaid
flowchart LR
    subgraph WebClients["Web clients"]
        hCustomer["Customer portal"]
        hDashboard["Admin dashboard"]
    end
    subgraph ApiLayer["API layer"]
        hApi["FastAPI application"]
        hAuth["JWT and role checks"]
        hClaim["Claim, evidence, and review APIs"]
    end
    subgraph WorkflowLayer["Workflow layer"]
        hWorker["Workflow execution service"]
        hGraph["LangGraph graph"]
        hModel["Model adapters"]
        hDomain["Deterministic domain services"]
    end
    subgraph DataLayer["Data and telemetry"]
        hMySql[("MySQL")]
        hEvidence[("Local evidence storage")]
        hCheck[("Graph checkpointer")]
        hAudit[("Agent execution audit")]
    end

    hCustomer -->|"HTTPS"| hApi
    hDashboard -->|"HTTPS"| hApi
    hApi -->|"authenticate and authorize"| hAuth
    hAuth --> hClaim
    hClaim -->|"create run and execute"| hWorker
    hClaim -->|"resume paused run"| hWorker
    hWorker --> hGraph
    hGraph -->|"invoke configured provider"| hModel
    hGraph -->|"read and calculate"| hDomain
    hClaim -->|"claims and mock records"| hMySql
    hDomain -->|"policy, history, repair references"| hMySql
    hClaim -->|"upload and retrieve by reference"| hEvidence
    hGraph -->|"checkpoint by thread id"| hCheck
    hGraph -->|"record node outcomes"| hAudit

    classDef client fill:#DBEAFE,stroke:#2563EB,color:#0F172A
    classDef orchestration fill:#EDE9FE,stroke:#7C3AED,color:#0F172A
    classDef deterministic fill:#CCFBF1,stroke:#0F766E,color:#0F172A
    classDef review fill:#FEF3C7,stroke:#D97706,color:#0F172A
    classDef storage fill:#E2E8F0,stroke:#475569,color:#0F172A
    class hCustomer,hDashboard,hApi,hAuth,hClaim client
    class hWorker,hGraph,hModel orchestration
    class hDomain deterministic
    class hMySql,hEvidence,hCheck,hAudit storage
```

### Color key

| Color | Meaning |
|---|---|
| Blue | User-facing web applications and API |
| Violet | LangGraph orchestration and model integration |
| Teal | Deterministic business/demo logic |
| Amber | Human review and workflow pauses |
| Slate | Persistence, files, and observability |

The flowchart includes fills and borders for the groups above; use this key when adding nodes or expanding the diagram.

## 3. Logical components

| Component | Responsibility | Owns / does not own |
|---|---|---|
| Customer portal | Claim creation, evidence upload, progress and result view | Owns presentation state; does not decide coverage or fraud |
| Staff dashboard | Actionable and handled queues, run details, and review actions | Owns reviewer interaction; all decisions are submitted to the API |
| FastAPI API | Authentication, request validation, claim/run lifecycle, status and review endpoints | Owns transport and application use cases; does not host prompt logic |
| Claim intake module | Creates claim and evidence records; validates file metadata; starts a workflow run | Owns initial claim lifecycle |
| Workflow execution service | Starts/resumes graph runs in the API process | Owns application workflow-run metadata and invokes LangGraph |
| LangGraph orchestrator | Manages state, fan-out/fan-in, transitions, interrupt, and checkpointing | Owns control flow; delegates bounded tasks to nodes |
| Agent/model adapters | Invoke model provider APIs and parse structured outputs | Own model transport and output validation; cannot directly update claim tables |
| Deterministic services | Policy fixture lookup, history retrieval, cost comparison, risk arithmetic, settlement arithmetic | Own repeatable demo rules and results |
| Repositories | Encapsulate MySQL reads and writes | Own persistence access; provide typed application data |
| Evidence storage | Stores uploaded policy PDFs, images, and claim documents on the configured local filesystem | Owns bytes; MySQL stores metadata and opaque object keys |
| Execution audit | Records per-node execution status and metadata in MySQL; optional terminal trace events use best-effort redaction | Supports operational review; it is not a LangSmith integration or source of business state |

## 4. Suggested backend package boundaries

```text
backend/
  app/
    api/                 # FastAPI routers and response DTOs
    auth/                # Password hashing, JWT parsing, and RBAC
    claims/              # Claim lifecycle and persistence services
    db/                  # SQLAlchemy models, migrations support, seed data
    evidence/            # Local evidence storage adapter
    repositories/        # MySQL repository classes
    workflow/
      graph.py           # StateGraph nodes, edges, interrupts, and routing
      state.py           # Typed ClaimState and result types
      openai_*.py        # Provider-backed specialist adapters
      repair_costs.py    # Catalog loading and validation
      repair_knowledge_base.py # Deterministic garage-line pricing
      parts.py           # Canonical part taxonomy
      tracing.py         # Sanitized terminal trace events
    tests/
```

Keep graph construction separate from node implementation. This lets tests invoke a node directly and lets graph tests use fake node dependencies.

## 5. Main interfaces

| Interaction | Baseline behavior |
|---|---|
| Create claim | Validate request; persist claim; return claim ID |
| Upload evidence | Validate image/document signatures and size, store bytes outside MySQL, and persist evidence metadata |
| Retrieve or remove evidence | Authorize by claim ownership; return content by evidence ID or remove it only while the claim is a draft |
| Submit claim | Mark processing, create workflow run and stable `thread_id`, execute the graph, and return the latest assessment |
| Get claim status | Return claim lifecycle and latest workflow status; do not expose raw internal prompts |
| Get customer assessment | Return customer-safe journey milestones, evidence-request instructions, and the recommended settlement breakdown; omit fraud indicators, internal route reasons, and staff comments |
| Get staff assessment | Return node outcomes, route reason, score features, staff review history, and settlement calculation for authorized demo review |
| List staff queue | Filter claims by `actionable`, `handled`, or `all`; handled work is scoped to the current reviewer, while administrators can browse all claims |
| Submit review | Persist reviewer choice and reason; resume the paused graph using the existing `thread_id` |

The customer journey is backed by durable claim timeline events rather than inferred from the latest status alone. Status refresh is periodic while a claim is being processed or reviewed. A settlement response is a recommendation only; it does not mean that a payment was made.

Detailed endpoint schemas belong in a later API contract document; this HLD establishes only the component boundary.

## 6. Runtime and data flow

1. The portal submits claim data and files through the API.
2. The API stores claim metadata in MySQL and evidence bytes in evidence storage.
3. Submission creates a workflow run and invokes LangGraph using `thread_id` in the API process.
4. Intake normalizes claim input.
5. Independent analysis nodes run concurrently and write to separate state fields.
6. Deterministic nodes combine results, calculate educational risk signals, and route.
7. A review route interrupts and checkpoints the graph. The dashboard submits a review decision; the API resumes it in process.
8. The workflow service persists run results, review decisions, timeline milestones, and per-node execution records after graph invocation or resume.
9. The API serves customer-safe status and results; internal route reasons and fraud details remain staff-only. Optional terminal tracing is disabled by default and redacts data on a best-effort basis.

## 7. Deployment shape

### Local development

- Angular development server.
- FastAPI API container.
- No separate queue or worker process in the current implementation.
- MySQL with seed fixtures.
- Local evidence directory, defaulting to `backend/data/evidence`.
- MySQL-backed LangGraph checkpointer; graph unit tests use `MemorySaver`.
- Optional local terminal tracing with best-effort redaction; no LangSmith integration is currently configured.

### Portfolio container deployment

- Angular static assets served separately or through a small web container.
- FastAPI API runs graph execution in process. Separate worker containers are optional future deployment work.
- Managed MySQL-compatible database and durable evidence storage.
- A shared durable LangGraph checkpointer and queue adapter selected and tested before deployment.
- Secrets are injected at runtime; they are not committed in Compose files or source control.

Do not treat an ephemeral container filesystem or in-memory queue/checkpointer as durable across restarts or replicas.

## 8. Key design choices

- **Modular monolith first:** Separate code and runtime responsibilities without splitting every module into a network service.
- **In-process workflow execution:** Claim submission currently awaits graph execution in the FastAPI process. Move long-running model work to a durable worker/queue before production traffic.
- **Separate graph checkpoint from domain schema:** Graph resume data and application records have different lifecycles and access patterns.
- **Provider adapters:** Keep provider SDK details outside graph routing and scoring logic.
- **Pure deterministic rules:** Scoring and settlement should be independently unit-testable.
- **No raw files in state or traces:** State carries IDs, extracted structured facts, and storage references.
- **Local evidence adapter:** Files default to `backend/data/evidence`; configure `APP_EVIDENCE_STORAGE_PATH` for a mounted directory. The local adapter is not malware scanning or full file decoding.

## 9. Operational failure boundaries

| Failure | Expected system behavior |
|---|---|
| API validation error | Return a typed client error before graph execution |
| Graph execution unavailable | Return or persist a failed/review-required run outcome; do not claim a successful assessment |
| Model timeout, rate limit, or invalid structure | No general graph retry; record required-node failure and route to review. Only the documented truncated intake/optional summary responses get a larger-output retry |
| MySQL unavailable | Fail the affected node/run visibly; do not invent policy/history values |
| Checkpointer unavailable | Fail the affected workflow operation; do not claim that a review pause was saved |
| Optional terminal trace disabled | Continue workflow without terminal trace output; persisted execution-audit rows remain separate |

## 10. Remaining work before production deployment

1. Add a durable queue and worker for model-backed graph runs.
2. Deploy evidence files to durable object storage with malware scanning, retention, and access controls.
3. Validate provider privacy terms and data-handling settings before submitting any real policy or claim documents.
4. Add LangSmith only if desired, with explicit redaction and trace-retention controls; it is not part of the current application.
5. Test MySQL/checkpointer durability, backups, concurrency, and supported-version constraints for the target deployment.
