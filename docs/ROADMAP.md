# CivicSignal roadmap

## December 14, 2026 audit (historical pre-setup)

For current status, consult [PROGRESS.md](PROGRESS.md). This audit predates merged Auth and contracts work.

The pre-setup remote `main` tip was `36dfaa732d8fadc54ecbf1b13b402c8be12732c0`, the initial release. Git showed no later commits or local source changes. The [November progress report](PROGRESS.md) records earlier runtime checks.

- The Angular portal and dashboard provide demonstration screens for account forms, reports, image preview, maps, filtering and municipal review. They use in-repository fixtures. Browser-to-API integration is pending.
- The six Java projects provide application entry points, Eureka and Gateway configuration, datasource settings, Actuator and OpenAPI configuration where applicable. They contain no business controllers, entities, repositories, migrations or Java tests. Gateway route definitions alone do not verify business API behavior.
- Compose configuration parses and defines PostGIS, RabbitMQ and a source-built MinIO with named volumes and health checks. The Docker Desktop Linux engine was offline during this audit, so container health and connected smoke checks could not be repeated. The Angular and Eureka ports also had no local listener during the audit.
- FastAPI serves the health endpoint. Training, model serving and asynchronous event consumers are pending. The existing Python test needs a running Uvicorn instance.
- The shared Angular test is standalone. Live identity, report persistence, intervention transitions and broker processing lack integration coverage. A clean MinIO build also requires access to the upstream source and dependencies.

The [v2.1 UML and architecture specification](CivicSignal_Conception_UML_Architecture_PFA_EMSI.pdf) governs sequencing and ownership. The [v2.0 requirements](CivicSignal_Cahier_des_charges_PFA_EMSI%20%281%29.pdf) supply context.

## Phases and acceptance criteria

| Priority | Scope and dependency | Acceptance criteria |
| --- | --- | --- |
| 0. Collaboration baseline | Review the CI and branch workflow. Agree on service owners and the v2.1 API, role and event contracts before parallel implementation. | A teammate can build from a clean checkout. Three workflows report results. Owners and reviewers agree on interfaces and migration order. |
| 1. Identity and access | EF01. Auth migrations and registration, login, refresh and logout. Gateway and services enforce the documented roles. This precedes live report submission. | A citizen can register and sign in. Session refresh and logout follow v2.1. Protected operations reject missing or unauthorized sessions. Automated tests cover the allowed roles and ownership checks. |
| 2. Report submission and tracking | EF02–04 and EF12. Report migrations, text, photos in MinIO and PostGIS coordinates. Connect the portal and agree on the ReportCreated payload with Workflow and AI. | An authenticated citizen submits a valid report with location and photos and sees it after reload. Invalid inputs receive actionable errors. A different citizen cannot read it. Persistence and event publication are checked against the local stack. |
| 3. Municipal workflow and notifications | EF08–11, EF13–14 and EF16. Build on persistent reports and agreed event contracts. Add priority, assignment, status history, staff views, map and statistics. Deliver SSE and configure test email. | Staff can review and assign a report. Assigned agents can move it through authorized states. Invalid transitions return 409. The citizen sees current status and receives a notification. Dashboard totals and filters reflect persisted data. Replayed events do not duplicate effects. |
| 4. Assisted analysis | EF05–07, EF09 and EF15. In parallel with phases 1–3, record dataset rights, labels and evaluation splits. Integrate models after photo storage and event handling are available. | Versioned classification and severity results have reproducible evaluation metrics. Duplicate candidates include supporting evidence and require authorized review. Staff can correct suggestions. Failed analysis reaches a retry or manual review path. Cost estimates state their source or indicate unavailability. |
| 5. Release verification | Depends on the complete citizen and staff flows. | A fresh environment can reproduce migrations and deployment. A smoke test covers submission, review, assignment, notification and closure. Documentation records supported behavior and known limits. |

## Historical proposed ownership (superseded by [TEAM.md](TEAM.md))

| Developer | Primary ownership | First task |
| --- | --- | --- |
| Marouane | Auth, Gateway, Eureka, Report and citizen portal | Define identity and report API contracts, then deliver Auth migrations and a tested sign-in flow. |
| Yazid | Workflow, Notification, municipal dashboard and AI service | Define Workflow state transitions and event fixtures, then implement its internal state model and tests while assembling the AI evaluation plan. |
| Both | Shared Angular library, API and event schemas, infrastructure, compatibility checks and release decisions | Review shared contracts and agree on acceptance tests before implementing endpoints or consumers. |

The prior proposal is retained for history; use TEAM.md for the agreed assignments. The service owner reviews cross-service changes, and the other student reviews each PR. See the [contribution guide](../CONTRIBUTING.md) for branch and review rules.
