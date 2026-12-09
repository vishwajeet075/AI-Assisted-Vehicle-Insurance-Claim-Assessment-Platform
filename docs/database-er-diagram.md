# Database ER Diagram and Data Design

## 1. Scope

The current SQLAlchemy models are in `backend/app/db/models.py`; migrations are the schema source of truth. MySQL stores domain records, extracted policy facts, workflow summaries, assessments, review history, timeline events, and evidence metadata. Uploaded bytes are kept separately in local evidence storage. LangGraph checkpoint tables are managed by the MySQL checkpointer and are not application-owned entities in this diagram.

Policy PDFs are customer-submitted evidence. Local educational mode accepts customer confirmation and stores `verification_status=customer_confirmed`; this is not independent ownership verification. Test and production modes require an injected verifier to set `verification_status=independently_verified`. Seeded demo users intentionally have no password hash and cannot log in. `repair_cost_master` remains as a legacy table but is not seeded or used by the current claim-time repair estimator.

## 2. Relationship overview

<!-- mermaid-checked: no \n, no em-dash/en-dash, no {} in labels, subgraphs are id["label"], arrows are -->|"label"|, all subgraphs closed by end, ids unique -->
```mermaid
flowchart LR
    dIdentity["Users, policies, policy documents"]
    dClaim["Claims, images, documents"]
    dWorkflow["Workflow runs, node execution logs"]
    dAssessment["Estimate, fraud, settlement results"]
    dReview["Reviews, customer timeline"]
    dCatalog["Repair price references"]

    dIdentity -->|"owns or submits"| dClaim
    dClaim -->|"starts assessment runs"| dWorkflow
    dWorkflow -->|"persists results"| dAssessment
    dWorkflow -->|"records review and status"| dReview
    dCatalog -->|"provides advisory ranges"| dAssessment

    classDef identity fill:#DBEAFE,stroke:#2563EB,color:#0F172A
    classDef claim fill:#CCFBF1,stroke:#0F766E,color:#0F172A
    classDef workflow fill:#EDE9FE,stroke:#7C3AED,color:#0F172A
    classDef outcome fill:#FFEDD5,stroke:#EA580C,color:#0F172A
    classDef support fill:#E2E8F0,stroke:#475569,color:#0F172A
    class dIdentity identity
    class dClaim claim
    class dWorkflow workflow
    class dAssessment outcome
    class dReview support
    class dCatalog support
```

## 3. Entity relationships

<!-- mermaid-checked: every attribute is `<type> <name> [<key>] ["<description>"]` with at most one of PK/FK/UK, no \n in descriptions, no {} in descriptions, every relationship label is double-quoted -->
```mermaid
erDiagram
    Users ||--o{ Policies : "owns"
    Users ||--o{ PolicyDocuments : "uploads"
    PolicyDocuments ||--o{ Policies : "source document"
    Users ||--o{ Claims : "submits"
    Policies ||--o{ Claims : "covers"
    Claims ||--o{ ClaimImages : "has image evidence"
    Claims ||--o{ ClaimDocuments : "has document evidence"
    Claims ||--o{ WorkflowRuns : "has runs"
    Claims ||--o{ ClaimTimelineEvents : "has milestones"
    WorkflowRuns ||--o{ ClaimTimelineEvents : "may be associated"
    WorkflowRuns ||--o{ AgentExecutionLogs : "records node attempts"
    WorkflowRuns ||--o| EstimateExtractions : "extracts estimate"
    ClaimDocuments ||--o{ EstimateExtractions : "source document"
    EstimateExtractions ||--o{ EstimateExtractionItems : "contains lines"
    WorkflowRuns ||--o| EstimateValidations : "compares estimate"
    WorkflowRuns ||--o| FraudAssessments : "records risk"
    WorkflowRuns ||--o| SettlementResults : "calculates payout"
    WorkflowRuns ||--o{ ClaimReviews : "has review decisions"
    Users ||--o{ ClaimReviews : "performs review"
    Users ||--o{ ClaimHistory : "has mock history"

    Users {
        int id PK
        string email UK
        string password_hash
        string role
        boolean is_active
        datetime created_at
    }
    PolicyDocuments {
        int id PK
        int customer_id FK
        string object_key
        string sha256
        string parse_status
        string extraction_status
        string extraction_method
        json extracted_json
    }
    Policies {
        int id PK
        int customer_id FK
        int source_document_id FK
        string policy_number UK
        string vehicle_registration
        string vehicle_make
        string vehicle_model
        int vehicle_year
        string status
        string coverage_type
        date start_date
        date end_date
        decimal coverage_limit
        decimal deductible
        boolean zero_dep
        string verification_status
    }
    Claims {
        int id PK
        int customer_id FK
        int policy_id FK
        string claim_number UK
        string status
        datetime incident_at
        string description
        decimal reported_repair_amount
    }
    ClaimImages {
        int id PK
        int claim_id FK
        string object_key UK
        string mime_type
        string sha256
        int size_bytes
        string quality_status
    }
    ClaimDocuments {
        int id PK
        int claim_id FK
        string object_key UK
        string document_type
        string mime_type
        string sha256
        int size_bytes
        string parse_status
    }
    ClaimHistory {
        int id PK
        int customer_id FK
        string mock_reference UK
        date claim_date
        string claim_type
        decimal reported_amount
        string outcome
    }
    WorkflowRuns {
        int id PK
        string run_id UK
        int claim_id FK
        string thread_id UK
        string graph_version
        int state_schema_version
        string status
        string route
        int fraud_score
        decimal recommended_payout
        json assessment_summary
    }
    AgentExecutionLogs {
        int id PK
        string workflow_run_id FK
        string node_name
        string agent_name
        string model_name
        string status
        int attempt_number
        int latency_ms
        string error_code
    }
    EstimateExtractions {
        int id PK
        string workflow_run_id FK
        int source_document_id FK
        string extraction_method
        string status
        decimal reported_total
        decimal extracted_total
        decimal confidence
    }
    EstimateExtractionItems {
        int id PK
        int estimate_extraction_id FK
        int line_number
        string description
        string category
        string normalized_part_key
        decimal quantity
        decimal unit_amount
        decimal line_total
    }
    EstimateValidations {
        int id PK
        string workflow_run_id FK
        int estimate_extraction_id FK
        string status
        decimal expected_min_amount
        decimal expected_max_amount
        decimal reported_amount
        decimal variance_score
        json market_sources
    }
    FraudAssessments {
        int id PK
        string workflow_run_id FK
        string status
        int score
        string category
        json feature_scores
        json anomaly_indicators
        string summary
    }
    SettlementResults {
        int id PK
        string workflow_run_id FK
        string status
        decimal reported_amount
        decimal approved_amount
        decimal coverage_limit
        decimal deductible
        decimal recommended_payout
        string rule_version
    }
    ClaimReviews {
        int id PK
        string workflow_run_id FK
        int reviewer_id FK
        int review_sequence
        string recommended_route
        string decision
        string comment
        json evidence_snapshot
    }
    RepairPriceReferences {
        int id PK
        string reference_key UK
        string scope_type
        string scope_key
        string make
        string model
        int model_year
        string vehicle_class
        string price_basis
        decimal minimum_amount
        decimal maximum_amount
        string unit
        string source_title
        string source_url
        date source_observed_at
        string reference_origin
        string fixture_version
        boolean active
    }
    RepairCostMaster {
        int id PK
        string part_key UK
        decimal unit_amount
        string currency
        string fixture_version
        boolean active
    }
    ClaimTimelineEvents {
        int id PK
        int claim_id FK
        string workflow_run_id FK
        string event_key UK
        string event_type
        datetime created_at
    }
```

`repair_price_references` is a versioned lookup catalog without a foreign-key relationship to a claim result. Its rows are matched by normalized repair scope and vehicle identity or supported vehicle class. `repair_cost_master` is legacy and is not used in that lookup path.

## 4. Table responsibilities

| Table | Responsibility |
|---|---|
| `users` | Customer and staff identities, role, activation, and password hash |
| `policy_documents` | Uploaded policy-document metadata and extracted facts/method/status |
| `policies` | Customer-confirmed policy and insured-vehicle facts, coverage, add-ons, and extraction provenance |
| `claims` | Claim identity, owner, policy, lifecycle, incident description, and optional manual estimate cross-check |
| `claim_images`, `claim_documents` | Evidence metadata, opaque local object key, checksum, content type, size, and processing state |
| `claim_history` | Synthetic historical claims used by educational risk features |
| `workflow_runs` | Graph run/version/status/route summary and staff assessment packet |
| `agent_execution_logs` | Per-node/model attempt metadata; raw prompts, responses, and file bytes are excluded |
| `estimate_extractions`, `estimate_extraction_items` | Extracted garage estimate and its normalized line items |
| `estimate_validations` | Deterministic reference comparison, ranges, provenance, coverage, and status |
| `fraud_assessments` | Educational risk score, feature values, anomaly codes, and summary |
| `settlement_results` | Deterministic payout recommendation and calculation inputs |
| `claim_reviews` | Ordered, role-attributed reviewer decisions and evidence snapshots |
| `claim_timeline_events` | Idempotent customer/staff lifecycle milestones across workflow runs |
| `repair_price_references` | Versioned public-source or explicitly illustrative repair ranges |
| `repair_cost_master` | Retained legacy catalog table; unused by current claim-time estimation |

There are no application tables named `notifications`, `audit_logs`, or `estimate_validation_items`. Customer notices are represented by in-app lifecycle/timeline data; external email/SMS delivery is not implemented. Audit data uses workflow, node execution, and review records rather than a generic audit table.

## 5. Storage and constraints

- MySQL stores money in fixed-precision decimal columns. Keep calculations in `Decimal`, not binary floating point.
- `workflow_runs.run_id` and `thread_id` are unique. Result tables enforce at most one extraction, validation, fraud assessment, or settlement result per run where defined.
- `claim_reviews` has a unique `(workflow_run_id, review_sequence)` constraint; `claim_timeline_events.event_key` is unique for idempotent milestone recording.
- Evidence bytes are written to local filesystem storage by default under `backend/data/evidence`; MySQL stores only opaque keys and metadata. The directory is excluded from Git.
- The MySQL checkpointer creates and manages its own tables during API lifespan startup. It requires MySQL 8.0.19 or newer; the currently used checkpointer package documents an incompatibility with MySQL 9.6.0 and newer.

## 6. Migrations and seed data

Apply the current schema with Alembic through `head`; use the repeatable seed command for synthetic users, policies, claim-history entries, and repair-reference data. Migrations define the schema, and seed code supplies the local educational fixtures. Do not run destructive data-clearing operations against a shared or production database.

Seeded demo staff/customer data is intentionally non-login unless a password hash is explicitly created through the supported bootstrap flow. Local claim assessment accepts customer-confirmed policy ownership for the educational demo only; test and production eligibility fails closed unless the policy is independently verified.

## 7. Production gaps

The educational baseline uses local evidence files, mock policies/history, and advisory repair references. A production deployment would require insurer-backed policy ownership/coverage verification, durable object storage, malware scanning, retention/deletion policies, robust backup/restore, and operational database controls. These are not implied by the current schema or demo UI.
