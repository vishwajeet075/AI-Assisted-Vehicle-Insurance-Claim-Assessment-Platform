# Vehicle Claim Assessment Platform - Design Docs

This folder documents the implemented behavior of an educational vehicle-claim platform. The code and tests are authoritative where a design note and implementation differ.

> **Scope:** This project demonstrates LangGraph orchestration, specialized model-backed tasks, deterministic rules, parallel analysis, role-validated human review, and a resumable workflow. Customer policy PDFs are extracted and confirmed by the customer, but are not authenticated with an insurer. Policies, history, repair references, risk indicators, and payouts remain educational data. LangSmith is not currently integrated.

## Read in this order

Start with the repository [README](../README.md) for a project overview and local setup links.

1. [Architecture Vision](./architecture-vision.md) - goals, scope, personas, principles, and success criteria.
2. [High-Level Design](./high-level-design.md) - components, boundaries, technology roles, interfaces, and deployment shape.
3. [LangGraph Workflow](./langgraph-workflow.md) - graph topology, parallel branches, routing, retries, and human review.
4. [State Design](./state-design.md) - typed graph state, ownership, reducers, persistence, and state evolution.
5. [Agent Design](./agent-design.md) - responsibilities, model assignments, contracts, prompts, and failure behavior.
6. [Database ER Diagram](./database-er-diagram.md) - mock domain schema, relationships, and storage responsibilities.
7. [Architecture diagrams](../.github/modernize/assessment/engines/facts/architecture-diagram.md) - application architecture and component relationships.

## Claim journey visual

![Plain-language diagram of the vehicle claim workflow](./langgraph-claim-flow.jpg)

The visual shows the customer submission, system checks, staff-review path, fraud-investigation handoff, and payout recommendation.

For a plain-language view of the [workflow map](./langgraph-orchestration-map.jpg), see how checks run together, results are combined, and a claim is routed to automatic or staff review.

For a plain-language view of the [people and systems around a claim](./claim-platform-actors.jpg), see the customer, staff roles, claim workflow, and supporting services, including the claims-officer and investigator handoff.

## Architecture at a glance

The API accepts a claim and evidence, creates a workflow run, and awaits LangGraph execution in the API process. Independent assessment branches run in parallel; deterministic nodes combine their outputs; conditional edges either pause for staff review or calculate an educational payout recommendation.

<!-- mermaid-checked: no \n, no em-dash/en-dash, no {} in labels, subgraphs are id["label"], arrows are -->|"label"|, all subgraphs closed by end, ids unique -->
```mermaid
flowchart LR
    subgraph Experience["Experience"]
        Customer["Customer portal"]
        Officer["Admin dashboard"]
    end
    subgraph Backend["Application"]
        Api["FastAPI"]
        Graph["LangGraph"]
        Agents["Specialized nodes"]
        Rules["Deterministic rules"]
    end
    subgraph Persistence["Persistence"]
        MySQL[("MySQL mock data")]
        Files[("Local evidence files")]
        Checkpoint[("MySQL checkpoints")]
    end
    subgraph Telemetry["Observability"]
        Logs[("Execution audit logs")]
    end

    Customer -->|"submit and track"| Api
    Officer -->|"review and resume"| Api
    Api -->|"start or resume run"| Graph
    Graph -->|"invoke bounded tasks"| Agents
    Graph -->|"evaluate rules"| Rules
    Agents -->|"read mock records"| MySQL
    Rules -->|"read costs and policy facts"| MySQL
    Api -->|"store evidence references"| Files
    Graph -->|"save resumable state"| Checkpoint
    Graph -->|"record node outcomes"| Logs

    classDef client fill:#DBEAFE,stroke:#2563EB,color:#0F172A
    classDef orchestration fill:#EDE9FE,stroke:#7C3AED,color:#0F172A
    classDef deterministic fill:#CCFBF1,stroke:#0F766E,color:#0F172A
    classDef storage fill:#E2E8F0,stroke:#475569,color:#0F172A
    class Customer,Officer,Api client
    class Graph,Agents orchestration
    class Rules deterministic
    class MySQL,Files,Checkpoint,Logs storage
```

## Shared design conventions

- The graph orchestrator owns sequencing and routing. Nodes do not directly invoke one another.
- Every node has a typed input/output contract and writes only its owned state field.
- LLM output is untrusted until parsed and validated. Business arithmetic and routing thresholds are deterministic code.
- A model failure or low-confidence result is represented explicitly; it must not look like a successful assessment.
- `claim_id` identifies the business claim. `thread_id` identifies one resumable LangGraph execution.
- Prompt versions, model identifiers, graph version, route reason, and human decisions are recorded to make a run explainable.
- Diagrams use a consistent palette: blue for user/API, violet for orchestration/LLMs, teal for deterministic services, amber for review, and slate for storage/observability.

## Implemented baseline

| Area | Implemented behavior |
|---|---|
| API and authentication | FastAPI, JWT bearer authentication, customer/officer/investigator/admin RBAC, claim and review endpoints |
| Persistence | MySQL domain records, extracted policy documents, workflow summaries, assessment results, review/timeline history, evidence metadata, and LangGraph checkpoints |
| Evidence | Customer policy PDF extraction, vehicle image and garage-estimate upload, validation, retrieval, draft deletion, and evidence resubmission |
| Agent workflow | Policy PDF extraction, Claim Intake, Damage Assessment, Estimate Extraction, Policy Interpretation, optional Estimate Validation summary, and Fraud Analysis use configured OpenAI-compatible models |
| Knowledge base | Deterministic vehicle-specific and operation reference catalog; 26 public CarDekho references plus clearly labeled educational fixture ranges |
| Cost validation | Garage-estimate lines are the only pricing scope; public references take priority over educational assumptions |
| Cross-evidence | Vision parts are compared with extracted estimate parts separately and do not expand or reduce the cost scope |
| Fraud and settlement | Deterministic educational fraud components, routing, and settlement calculation |
| Human review | LangGraph interrupt/resume with role-validated approvals, referral, fraud decisions, rejection, and evidence requests |
| Customer progress | Durable milestone timeline with customer-safe wording; polling refreshes active claims and keeps fraud indicators, route reasons, and staff comments private |
| Staff queues | Separate actionable and handled work queues; administrators can also browse all claims |
| Settlement display | Clear recommended-payout breakdown with an explicit notice that the recommendation is not a recorded payment |
| Observability | Persisted agent execution logs and optional local `AGENT_TRACE` output with best-effort redaction; no LangSmith integration |
| Frontend | Angular 20 customer portal and staff review interface |

## Current limits

- The workflow executes synchronously from the API submit call; no external queue or worker process is implemented.
- LangSmith is not currently wired into the application. Persisted node audit rows and optional local traces are available; trace redaction is best-effort, so keep tracing disabled outside isolated local development.
- Evidence is stored on the local filesystem. Upload validation checks type/signature and size, but does not provide malware scanning. Policy PDFs use text extraction with keyword-based context selection and rendered-page visual extraction when text is insufficient; this is not vector-database RAG.
- The repair catalog is educational. Public values are observed source listings; fixture ranges are assumptions and must remain clearly labeled.
- Settlement and fraud scores are portfolio demonstrations, not insurer decisions.
- Policy upload and registration return `503` by default until an independently trusted verifier is wired through `create_app(policy_ownership_verifier=...)`. PDF extraction and customer confirmation alone never prove policy ownership; eligibility rejects unverified policy records.

The implementation is now more authoritative than the original proposed baseline. When code and documentation differ, the code and tests are the acceptance reference, and these documents describe that implemented behavior.
