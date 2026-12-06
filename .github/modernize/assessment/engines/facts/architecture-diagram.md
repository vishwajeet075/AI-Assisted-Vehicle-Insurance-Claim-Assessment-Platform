# Architecture Diagram

This document summarizes the implemented educational vehicle-claim application. The diagrams show deployed boundaries and principal component relationships, not insurer integrations or production infrastructure that is not present.

## Application Architecture

<!-- mermaid-checked: no \n, no em-dash/en-dash, no {} in labels, subgraphs are id["label"], arrows are -->|"label"|, all subgraphs closed by end, ids unique -->
```mermaid
flowchart TD
    subgraph ClientLayer["Client Layer"]
        subgraph AngularApp["Angular 20 Web App"]
            Customer["Customer portal"]
            Staff["Staff dashboard"]
            ApiClient["Angular API services"]
        end
    end
    subgraph ApplicationLayer["Application Layer - FastAPI"]
        Api["FastAPI application"]
        Auth["JWT and RBAC"]
        ClaimApi["Claim and evidence routes"]
        WorkflowSvc["Workflow service"]
        Graph["LangGraph StateGraph"]
        Agents["Bounded model adapters"]
        Rules["Deterministic claim rules"]
        ExecutionAudit["Agent execution audit"]
    end
    subgraph DataLayer["Data Layer"]
        MySQL[("MySQL domain records")]
        Checkpoint[("MySQL graph checkpoints")]
        Evidence[("Local evidence files")]
    end
    subgraph ExternalServices["External Service"]
        ModelProvider["Configured model provider"]
    end

    Customer -->|"submit and track claims"| ApiClient
    Staff -->|"review claim tasks"| ApiClient
    ApiClient -->|"HTTP API requests"| Api
    Api -->|"authorize requests"| Auth
    Api -->|"dispatch claim operations"| ClaimApi
    ClaimApi -->|"read and write records"| MySQL
    ClaimApi -->|"store and retrieve files"| Evidence
    ClaimApi -->|"start or resume assessment"| WorkflowSvc
    WorkflowSvc -->|"invoke graph"| Graph
    Graph -->|"run specialist analysis"| Agents
    Graph -->|"apply routing and payout rules"| Rules
    Graph -->|"save resumable state"| Checkpoint
    Graph -->|"record node outcomes"| ExecutionAudit
    ExecutionAudit -->|"persist execution metadata"| MySQL
    Agents -->|"structured model requests"| ModelProvider
```

### Technology Stack Summary

| Layer | Technology | Version | Purpose |
|---|---|---|---|
| Web UI | Angular, Angular Material, Tailwind CSS | Angular 20.3, Material 20.2, Tailwind 3.4 | Customer portal and staff review workspace |
| API | Python and FastAPI | Python 3.12, FastAPI 0.115 or newer below 1.0 | Authentication, claim lifecycle, evidence, and review endpoints |
| Orchestration | LangGraph | 1.x | Typed workflow state, parallel analysis, conditional routes, and review interrupts |
| Model access | OpenAI-compatible API and provider adapters | Configured by environment | Bounded intake, damage, extraction, policy, estimate-summary, and fraud tasks |
| Persistence | SQLAlchemy AsyncIO, AsyncMy, MySQL | SQLAlchemy 2.0, MySQL 8.0.19+ | Domain data, audit records, repair references, and graph checkpoints |
| Evidence storage | Local filesystem adapter | Application configured | Stores uploaded policy and claim evidence bytes |
| Authentication | JWT, Argon2, role dependencies | Application configured | Access tokens, password hashing, and role-based API access |
| Testing | Pytest, Jasmine, Karma | Project manifests | Backend and Angular test suites |
| Observability | Persisted node execution rows and optional terminal trace | Application configured | Operational workflow metadata; LangSmith is not integrated |

### Data Storage & External Services

MySQL stores users, customer-confirmed policy facts, claims, evidence metadata, workflow summaries, assessments, review history, and customer-safe timeline events. The MySQL LangGraph checkpointer owns its internal checkpoint tables. Uploaded bytes are stored locally under the configured evidence directory. Model-backed analysis calls a configured OpenAI-compatible provider. There is no message broker, external notification service, insurer verification API, or LangSmith integration.

### Key Architectural Decisions

- LangGraph coordinates independent bounded analysis nodes; deterministic code owns eligibility checks, routing, fraud scoring, and settlement arithmetic.
- The API process currently awaits graph execution synchronously; a durable worker and queue are production follow-up work.
- Human review is a persisted interrupt/resume flow. Risk indicators go to claims-officer triage before any investigator referral.

## Component Relationships

<!-- mermaid-checked: no \n, no em-dash/en-dash, no {} in labels, subgraphs are id["label"], arrows are -->|"label"|, all subgraphs closed by end, ids unique -->
```mermaid
flowchart LR
    subgraph cPresentation["Presentation"]
        cCustomerPages["Customer pages"]
        cStaffPages["Staff pages"]
        cApiClient["Angular API and auth services"]
    end
    subgraph cBusiness["Business Logic"]
        cRoutes["FastAPI route modules"]
        cSecurity["JWT and role dependencies"]
        cClaimService["Claim lifecycle service"]
        cWorkflowService["Workflow service"]
        cGraph["LangGraph graph"]
        cAdapters["Analysis adapters"]
        cRules["Deterministic rule nodes"]
        cEvidenceService["Evidence storage service"]
    end
    subgraph cDataAccess["Data Access"]
        cRepositories["SQLAlchemy repositories"]
        cExecAudit["Execution audit writer"]
        cMySQL[("MySQL records")]
        cCheckpointer[("Graph checkpoint tables")]
        cLocalFiles[("Local evidence directory")]
    end
    subgraph cInfrastructure["Infrastructure"]
        cSettings["Application settings"]
        cLogging["Structured logging"]
    end

    cCustomerPages -->|"uses"| cApiClient
    cStaffPages -->|"uses"| cApiClient
    cApiClient -->|"HTTP requests"| cRoutes
    cSecurity -.->|"guards"| cRoutes
    cRoutes -->|"claim operations"| cClaimService
    cRoutes -->|"evidence operations"| cEvidenceService
    cClaimService -->|"starts assessment"| cWorkflowService
    cClaimService -->|"loads claim data"| cRepositories
    cWorkflowService -->|"invokes and resumes"| cGraph
    cGraph -->|"requests structured analysis"| cAdapters
    cGraph -->|"evaluates rules"| cRules
    cGraph -->|"writes node metadata"| cExecAudit
    cGraph -->|"saves state"| cCheckpointer
    cAdapters -->|"loads claim evidence"| cEvidenceService
    cExecAudit -->|"persists attempts"| cMySQL
    cRepositories -->|"queries and updates"| cMySQL
    cEvidenceService -->|"reads and writes bytes"| cLocalFiles
    cSettings -.->|"configures"| cGraph
    cSettings -.->|"configures"| cAdapters
    cLogging -.->|"records application events"| cRoutes
```

### Component Inventory

| Component | Layer | Type | Responsibility |
|---|---|---|---|
| Customer pages | Presentation | Angular pages | Register, submit claims, upload evidence, and follow safe lifecycle milestones |
| Staff pages | Presentation | Angular pages | Browse review queues and inspect assessment findings |
| Angular API and auth services | Presentation | HTTP client and auth services | Attach bearer tokens and call backend contracts |
| FastAPI route modules | Business Logic | REST routes | Expose auth, claims, evidence, policy, and health endpoints |
| JWT and role dependencies | Business Logic | Security dependencies | Authenticate requests and enforce role and ownership boundaries |
| Claim lifecycle service | Business Logic | Application service | Validate lifecycle transitions, assignments, and evidence resubmission |
| Workflow service | Business Logic | Application service | Create runs, invoke/resume the graph, persist summaries, and create timeline events |
| LangGraph graph | Business Logic | StateGraph | Fan out specialist work, score signals, route claims, and pause for review |
| Analysis adapters | Business Logic | Provider adapters | Parse bounded structured outputs from configured models |
| Deterministic rule nodes | Business Logic | Domain logic | Check eligibility, compare estimate scopes, score risk, route, and calculate recommendation |
| Evidence storage service | Business Logic | Storage adapter | Validate evidence metadata and store/retrieve local file bytes |
| SQLAlchemy repositories | Data Access | Repositories | Persist and query user, policy, claim, workflow, and catalog records |
| Execution audit writer | Data Access | Audit adapter | Persist node attempt status and metadata without raw prompts or uploaded bytes |
| MySQL records | Data Access | Relational database | Store domain and application-level workflow data |
| Graph checkpoint tables | Data Access | Checkpointer storage | Resume paused LangGraph executions |
| Local evidence directory | Data Access | Filesystem | Store uploaded PDF and image bytes |
| Application settings | Infrastructure | Configuration | Supply database, provider, security, and storage configuration |
| Structured logging | Infrastructure | Logging | Emit operational logs and optional local trace events with best-effort redaction |
