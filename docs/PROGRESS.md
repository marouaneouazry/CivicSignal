# CivicSignal development progress

## Verified reconciliation — December 14–15, 2026

Audited develop at [5d361fc](https://github.com/marouaneouazry/CivicSignal/commit/5d361fc126d9f6db0fb6619e9aa1576a1e90e669), reconfirmed December 15. Consult [TEAM.md](TEAM.md) and [handoffs](handoffs/README.md); consult live GitHub for newer changes.

| Merged PR | Commit on develop | Scope | Verified merged CI |
| --- | --- | --- | --- |
| [#1](https://github.com/marouaneouazry/CivicSignal/pull/1) | [d59eca6](https://github.com/marouaneouazry/CivicSignal/commit/d59eca61661a0daa791bfeeee5870d85631a4e1a) | Foundation and collaboration CI | [Java](https://github.com/marouaneouazry/CivicSignal/actions/runs/49324016399), [Angular](https://github.com/marouaneouazry/CivicSignal/actions/runs/49324016098), [Python](https://github.com/marouaneouazry/CivicSignal/actions/runs/49324016391) — success |
| [#28](https://github.com/marouaneouazry/CivicSignal/pull/28) | [2989bdf](https://github.com/marouaneouazry/CivicSignal/commit/2989bdf0b5c5dd63e978d411e6374f8c1478f943) | API and integration contracts (#2) | [Java](https://github.com/marouaneouazry/CivicSignal/actions/runs/49324176545), [Angular](https://github.com/marouaneouazry/CivicSignal/actions/runs/49324176801), [Python](https://github.com/marouaneouazry/CivicSignal/actions/runs/49324176592) — success |
| [#29](https://github.com/marouaneouazry/CivicSignal/pull/29) | [8790e99](https://github.com/marouaneouazry/CivicSignal/commit/8790e99b99ddc114c1474bac17858bec06be2992) | Auth PostgreSQL migrations (#3) | [Java](https://github.com/marouaneouazry/CivicSignal/actions/runs/49328069562), [Angular](https://github.com/marouaneouazry/CivicSignal/actions/runs/49328069516), [Python](https://github.com/marouaneouazry/CivicSignal/actions/runs/49328069611) — success |
| [#30](https://github.com/marouaneouazry/CivicSignal/pull/30) | [5d361fc](https://github.com/marouaneouazry/CivicSignal/commit/5d361fc126d9f6db0fb6619e9aa1576a1e90e669) | Citizen registration and login (#4) | [Java](https://github.com/marouaneouazry/CivicSignal/actions/runs/49336767446), [Angular](https://github.com/marouaneouazry/CivicSignal/actions/runs/49336767338), [Python](https://github.com/marouaneouazry/CivicSignal/actions/runs/49336767407) — success |

### Implemented and evidenced

- Foundation: Eureka discovery, Gateway /api routing with prefix stripping, six Java Maven services, Angular portal/dashboard/shared library and FastAPI health endpoint. Compose pins PostgreSQL/PostGIS, RabbitMQ management and source-built MinIO, with named volumes, dedicated DB users, localhost bindings and health checks.
- API integration baseline (#2): approved contract document covers REST roles and ownership, errors, JWT and refresh, versioned RabbitMQ envelope, outbox/retries/deduplication, SSE and service boundaries. Documentation is not implementation.
- Auth schema (#3): Flyway V1 creates users, roles, user_roles and refresh_tokens; generated normalized email uniqueness, BCrypt format and SHA-256 refresh digest constraints, session family and lifecycle metadata. V2 seeds CITIZEN, MANAGER, AGENT and ADMIN. JPA repositories and Hibernate validation included.
- Auth registration/login (#4): AuthController implements POST /auth/register (201 citizen User) and /auth/login (200 Session); Gateway strips /api. BCrypt, generic invalid/disabled credential responses, duplicate email conflict, Problem Details, input/origin checks and local peer rate limits. Persistent RSA signing key configured outside Git; RS256 access JWT lasts 900 seconds. Login creates an opaque initial seven-day refresh session, stores only its SHA-256 digest, sets HttpOnly SameSite=Lax cookie scoped to /api/auth with Secure by default. Registration alone does not log in.
- AuthSchemaTest and AuthLoginTest cover PostgreSQL migrations, HTTP flows, duplicate registration, JWT claims/signatures, persistence and restart. Latest Java CI six jobs passed, including Auth step requiring both integration test reports without skips. Angular and Python workflows succeeded. Prior run links above; local tests not rerun in onboarding.

### Mock and pending work

- Portal account/report/tracking and dashboard metrics/filter/analysis screens are demo fixtures, not live API integrations. Shared types, themes and local previews are implemented UI.
- Report, Workflow, Notification business services and FastAPI AI remain skeletons. Compose broker uptime, route configuration, and contract docs do not prove domain operations, event publishing/consumption, reliable delivery, DLQ, SSE, model training or inference.
- [#5](https://github.com/marouaneouazry/CivicSignal/issues/5) refresh rotation, reuse/family revocation and logout are pending. Initial refresh session exists only.
- [#6](https://github.com/marouaneouazry/CivicSignal/issues/6) full Gateway and service authorization, JWKS, role/resource checks, trusted client-level throttling, CORS integration pending. Signing is not verification.
- [#10](https://github.com/marouaneouazry/CivicSignal/issues/10) event schemas, fixtures and retry/DLQ rules review pending; [#11](https://github.com/marouaneouazry/CivicSignal/issues/11) reliable outbox and deduplicating consumers pending. Do not start #10 before coordination PR merges.
- Report #7–#9, live portal #12–#13, Workflow/dashboard/notifications #14–#18, AI #19–#24, security/integration/deployment #25–#27 remain planned. See TEAM.md for dependencies.
- Issues #2–#27 were open/unassigned at initial audit; #2–#4 have merged PR evidence, separate from issue closure. Check live status rather than inferring completion.

### Audit evidence and limitations

Both original PDFs were retrieved and their text extracted (v2.0 18 pages, v2.1 27 pages). v2.1 replaces Flutter with Angular portal, defines two Angular apps, SSE/e-mail, database per service and async events. Gateway route config, checked source and historical CI support the reconciliation. Local Git clone failed due to network; remote refs/tree/files and CI were inspected through GitHub instead. The project board endpoint was inaccessible; no board column claims. Earlier Compose runtime checks below are historical author-reported, not rerun. No open PRs at the December 15 pre-delivery check.

---

## Historical November 24 snapshot (superseded for current status)

**Snapshot for November 24, 2026.** This is the project foundation for the November 26 supervisor demonstration. The MVP is in development.

### Completed components

| Component | Implemented and verified |
| --- | --- |
| Angular citizen portal | French landing, account forms, report form, photo preview, map location selection and sample tracking page |
| Angular municipal dashboard | Overview, mock KPIs and charts, report filtering and detail views with an analysis preview |
| Shared Angular library | Report types, status presentation, demonstration fixtures and shared SCSS theme |
| Eureka Server | Registry running on port 8761 |
| API Gateway | Running on port 8080 with configured service routes under `/api` |
| Java business services | Auth 8081, Report 8082, Workflow 8083, Notification 8084. Each has its own Maven project, datasource, Actuator and OpenAPI configuration. |
| FastAPI | AI service skeleton, `GET /ai/health`, API docs and an HTTP smoke test |

The reported development runtime had five Eureka clients registered as **UP**. They were the Gateway and the four business services. Registration verifies discovery. Business operations and integrated API responses are pending.

### Infrastructure verification

- Docker Compose started PostgreSQL, RabbitMQ and MinIO on Docker Desktop with WSL2. All three containers reported healthy.
- PostgreSQL 17.12 and PostGIS 3.7.0 were verified. Each dedicated owner authenticated over TCP to its own database and was denied access to the other three. The verified databases were `auth_db`, `report_db`, `workflow_db` and `notification_db`. PostGIS was confirmed in `report_db`.
- RabbitMQ 4.2.9 accepted connections on the AMQP port. Its management UI and authenticated HTTP API responded.
- MinIO `RELEASE.2025-10-15T17-29-55Z` was built from the pinned upstream revision. Its readiness endpoint, console and signed S3 bucket listing responded.
- Compose holds database, messaging and object storage state in local named volumes. The MinIO source build requires internet access on a fresh setup.

### Build and test results

- Angular production builds and the shared status test passed. Edge smoke checks covered all eight pages, report filtering, image preview, map position selection and 375 px layouts.
- Maven's test phase compiled all six Java projects with Java 21. Java test cases and end-to-end API tests are pending.
- FastAPI returned HTTP 200 with the expected health payload on the isolated smoke-test port 18087. The documented default development port is 8000.
- The Angular build emits warnings for Leaflet's module format and the deprecated shared library builder. Online OpenStreetMap tiles require network access. The map selection smoke test used unavailable tiles to cover the fallback.

### Pending features

Authentication and role enforcement, persistent report submission, migrations, municipal workflow rules, notifications, RabbitMQ publishing and consumers, frontend API integration, AI training and inference remain to be implemented. The current accounts, reports, metrics and AI labels are demonstration interactions or fixtures.

### Next priorities

1. Agree on v2.1 API contracts and migration ownership. Implement authentication and role enforcement.
2. Deliver one end-to-end report flow from the portal through the Gateway to Report Service and MinIO. Add integration coverage.
3. Implement workflow transitions and event publication, then integrate the municipal UI and notification delivery.
4. Curate evaluation data and train baseline image and severity models. Add duplicate detection after comparing models and tuning thresholds with reviewed examples.
