# CivicSignal team and coordination

The developers share responsibility for the project. The assignments below identify primary implementation ownership; service data boundaries remain those of architecture v2.1 and [API-CONTRACTS.md](API-CONTRACTS.md).

| Developer | Primary responsibility |
| --- | --- |
| Marouane (@marouaneouazry) | Auth, Gateway and authorization; Report Service, PostGIS and MinIO; citizen portal; AI image classification and severity prediction |
| Yazid (@yazidixon) | RabbitMQ and reliable delivery; Workflow Service; Notification Service and SSE; municipal dashboard; multimodal duplicate detection; optional cost estimation |
| Both | AI dataset preparation, shared FastAPI architecture and integration, model evaluation, cross-service integration, security, testing, deployment and documentation; shared Angular and infrastructure |

Coordinate Eureka/platform changes with both; Gateway owner leads discovery changes. Report owns geospatial queries and data persistence; Workflow owns status, assignment and priority. Yazid owns the event-delivery mechanism; coordinate Report outbox and AI consumer integration with their owners. Issue #17 spans Report queries and the municipal map; split subtasks with both owners rather than competing edits.

## Issue map (live status checked December 15, 2026)

Ownership below is a coordination assignment, not a change to live assignees. Issues #2–#4 have merged implementation evidence despite their open issue status. Check actual issue acceptance criteria and branches before starting; no issue status or assignee is changed by onboarding.

| Issue | Responsible | Dependencies recorded in issue | Live status / assignee |
| --- | --- | --- | --- |
| [#2](https://github.com/marouaneouazry/CivicSignal/issues/2) Agree on API ownership and integration contracts | Both | Confirm owners and complete collaboration review. | open; unassigned |
| [#3](https://github.com/marouaneouazry/CivicSignal/issues/3) Create Auth PostgreSQL migrations | Marouane | #2 | open; unassigned |
| [#4](https://github.com/marouaneouazry/CivicSignal/issues/4) Implement citizen registration and sign-in | Marouane | #3 | open; unassigned |
| [#5](https://github.com/marouaneouazry/CivicSignal/issues/5) Implement refresh rotation and logout | Marouane | #4 | open; unassigned |
| [#6](https://github.com/marouaneouazry/CivicSignal/issues/6) Enforce Gateway and service authorization | Marouane | #4 | open; unassigned |
| [#7](https://github.com/marouaneouazry/CivicSignal/issues/7) Create Report, PostGIS and spatial index migrations | Marouane | #2 | open; unassigned |
| [#8](https://github.com/marouaneouazry/CivicSignal/issues/8) Implement private MinIO photo storage | Marouane | #2 | open; unassigned |
| [#9](https://github.com/marouaneouazry/CivicSignal/issues/9) Implement persistent report submission and citizen tracking APIs | Marouane | #7, #8, #6 | open; unassigned |
| [#10](https://github.com/marouaneouazry/CivicSignal/issues/10) Define RabbitMQ event contracts and retry rules | Yazid | #2 | open; unassigned |
| [#11](https://github.com/marouaneouazry/CivicSignal/issues/11) Implement reliable report publication and consumer infrastructure | Yazid | #10, #9 | open; unassigned |
| [#12](https://github.com/marouaneouazry/CivicSignal/issues/12) Connect the citizen portal to live identity | Marouane | #5, #6 | open; unassigned |
| [#13](https://github.com/marouaneouazry/CivicSignal/issues/13) Connect citizen report submission and tracking | Marouane | #12, #9 | open; unassigned |
| [#14](https://github.com/marouaneouazry/CivicSignal/issues/14) Create Workflow migrations and report state machine | Yazid | #2, #10 | open; unassigned |
| [#15](https://github.com/marouaneouazry/CivicSignal/issues/15) Implement review, prioritization and assignment | Yazid | #14, #6, #11 | open; unassigned |
| [#16](https://github.com/marouaneouazry/CivicSignal/issues/16) Connect dashboard queues, details and staff actions | Yazid | #15, #9 | open; unassigned |
| [#17](https://github.com/marouaneouazry/CivicSignal/issues/17) Expose geospatial report queries and dashboard map | Marouane (queries) + Yazid (map) | #16, #7 | open; unassigned |
| [#18](https://github.com/marouaneouazry/CivicSignal/issues/18) Persist notifications and deliver SSE updates | Yazid | #11, #15, #6 | open; unassigned |
| [#19](https://github.com/marouaneouazry/CivicSignal/issues/19) Prepare licensed AI data and reproducible evaluation splits | Both | #2 | open; unassigned |
| [#20](https://github.com/marouaneouazry/CivicSignal/issues/20) Train and evaluate the classification baseline | Marouane | #19 | open; unassigned |
| [#21](https://github.com/marouaneouazry/CivicSignal/issues/21) Train and evaluate severity prediction | Marouane | #19 | open; unassigned |
| [#22](https://github.com/marouaneouazry/CivicSignal/issues/22) Detect and review possible duplicate reports | Yazid | #20, #7, #15 | open; unassigned |
| [#23](https://github.com/marouaneouazry/CivicSignal/issues/23) Integrate asynchronous AI analysis and manual fallback | Both | #20, #21, #11, #15 | open; unassigned |
| [#24](https://github.com/marouaneouazry/CivicSignal/issues/24) Add optional intervention cost estimation | Yazid | #15, #23 | open; unassigned |
| [#25](https://github.com/marouaneouazry/CivicSignal/issues/25) Verify access, upload and configuration security | Both | #6, #9, #15 | open; unassigned |
| [#26](https://github.com/marouaneouazry/CivicSignal/issues/26) Add cross-service integration and browser smoke coverage | Both | #13, #16, #18 | open; unassigned |
| [#27](https://github.com/marouaneouazry/CivicSignal/issues/27) Document deployment, startup and release checks | Both | #26, #25 | open; unassigned |

## Working together

- Consult [AGENTS.md](../AGENTS.md), [CONTRIBUTING.md](../CONTRIBUTING.md), [PROGRESS.md](PROGRESS.md) and [handoffs](handoffs/README.md). Record scope, dependencies and overlapping work in issues/PRs.
- Separate feature branches; consult affected owners for shared files, contracts, schemas and routes. Each developer reviews the other's PR; never merge automatically.
- Use independent handoffs and periodically reconcile progress rather than constantly editing one shared file.
- Use live [issues](https://github.com/marouaneouazry/CivicSignal/issues), [PRs](https://github.com/marouaneouazry/CivicSignal/pulls), [Actions](https://github.com/marouaneouazry/CivicSignal/actions) and [project board](https://github.com/users/marouaneouazry/projects/3). Board state could not be retrieved via the onboarding connector.
- Yazid's first development task is #10 after the coordination PR merges. Onboarding does not implement #10.
