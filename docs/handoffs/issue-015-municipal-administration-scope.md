# Municipal administration scope and Auth implementation

- Related work includes [Workflow and assignment #15](https://github.com/marouaneouazry/CivicSignal/issues/15), [dashboard #16](https://github.com/marouaneouazry/CivicSignal/issues/16) and [API contracts #2](https://github.com/marouaneouazry/CivicSignal/issues/2).
- Base `origin/develop` is `ca5ac15`, including merged [PR #55](https://github.com/marouaneouazry/CivicSignal/pull/55). Preparation branch is `codex/docs/auth-staff-administration-contract`.
- Yazid's review is requested on [draft PR #57](https://github.com/marouaneouazry/CivicSignal/pull/57). [Hosted checks](https://github.com/marouaneouazry/CivicSignal/pull/57/checks)
- Marouane owns Auth, Gateway and Report. Yazid owns Workflow and the municipal dashboard. The project deadline is December 24, 2026. See the [scope audit](https://github.com/marouaneouazry/CivicSignal/issues/15#issuecomment-7810579479) and [approved-scope coordination](https://github.com/marouaneouazry/CivicSignal/issues/15#issuecomment-7810743720).

## Baseline and original gaps

| Area | Existing behavior | Work required |
| --- | --- | --- |
| Departments | Workflow lists and creates departments. An administrator can list inactive departments. Managers see their own active department. The schema already has a stable UUID and an active flag. | Add administrator editing, activation and deactivation, audited mutations and a dashboard administration view. Preserve historical assignment references. Coordinate an additive `PUT /departments/{id}` contract. |
| Staff | Auth owns enabled state, roles and `departmentId`. The Gateway and Auth reserve user administration routes for administrators, but the public user controller only implements `GET /users/me`. Workflow has a signed internal staff lookup by UUID and rechecks live membership on privileged requests. The local end-to-end fixture uses synthetic SQL for its roles and membership. | Implement staff account management and first-admin provisioning without SQL. Define department membership writes, onboarding, session revocation and the permitted staff-role changes. Auth must consult Workflow for valid department IDs without cross-database access. |
| Categories | Report serves only active categories. The Gateway and Report already reserve category writes for administrators. The database preserves a stable UUID and a code used by report foreign keys, events and Workflow priority rules. The visible catalog initialization in the rehearsal is fixture-only. | Implement the approved write endpoints, an administrator read that includes inactive entries, audit records and an opt-in initial catalog. Keep codes immutable. Deactivation changes eligibility for new work and retains historical references. |
| Assignment | Workflow already checks the department, target role, enabled state and live membership on every assignment. It preserves reassignment history. The dashboard sends a UUID typed by the user. | Add a paginated and department-scoped list of eligible agents through Workflow, backed by the internal Auth directory. Keep the assignment write contract and repeat authoritative validation on submission. The dashboard can render names while submitting the UUID. |

Source rules are [architecture v2.1](../CivicSignal_Conception_UML_Architecture_PFA_EMSI.pdf) §3.2–3.3 and §4.2 for ownership and roles, and CU-06 and §6.3 for assignment and transitions. The approved [REST contracts](../API-CONTRACTS.md) include active citizen category reads and scoped manager department reads.

## Approved decisions

1. First-admin provisioning is operator-controlled and has no default credentials. Staff invitations are single-use, expire after 24 hours, and support revocation and reissuance. Administrators deliver them privately. Staff set their own passwords. Auth stores token digests and keeps raw tokens out of logs. SMTP is outside this iteration.
2. Mutations require live `ADMIN` authorization. Staff management applies to `MANAGER` and `AGENT` only. Auth revokes affected sessions. Routine changes that strand unresolved assignments return 409. Emergency recovery transitions require separate approval.
3. Report owns the starter catalog and explicit repeatable import. Codes stay immutable. The approved values are `POTHOLE` / Nid-de-poule, `WASTE` / Déchets et dépôts sauvages, and `STREETLIGHT` / Éclairage public. Existing entries and their activation state take precedence.

## Auth implementation in draft PR #57

- **Bootstrap.** The explicit `bootstrap-admin` command uses a hidden interactive password prompt, the existing normalization, password policy and BCrypt, and a PostgreSQL transaction advisory lock. It exits if any ADMIN already exists, including disabled administrators, and refuses to adopt an existing email. It records the first-admin audit within the transaction and starts no HTTP or discovery listener.
- **Invitations.** Auth V3 adds `staff_invitations` and `staff_admin_audit`. A CSPRNG token is returned only on issue and reissue. Auth stores its SHA-256 digest. Expiry is absolute at 24 hours. A row lock serializes redemption, revocation and reissuance. Password hashing, account creation, consumption and audit commit together. Invalid, expired, revoked and spent credentials receive a generic error. If citizen registration wins the email uniqueness race, the existing account keeps its citizen role and redemption fails. Redemption creates a disabled MANAGER or AGENT with no department and issues no session. This limits enrollment to an Auth-owned operation until Workflow can guarantee eligibility. Administrators distribute tokens through a trusted private channel.
- **Account lifecycle.** Auth checks the signed ADMIN role and locks and rechecks the live administrator record for each request. The directory exposes only single-role MANAGER or AGENT records. Profile changes and explicit refresh-session revocation are audited. Login, refresh and administrative revocation serialize on the target account row. Current access tokens keep their normal expiry. Operations that would change a staff member's role, department or enabled state fail with 503 before modifying account or session data. Read APIs, profile-only edits and refresh-session revocation are available.
- **Affected files.** Auth's command, controllers, DTOs, services, repositories, security, tests, README and V3 migration implement the change. Gateway matches the new public and administrator-only routes and tests their authorization. The Java CI workflow requires the new PostgreSQL test report. The [Auth API contract](../API-CONTRACTS.md#auth) records the wire formats, and the [operator instructions](../../backend/auth-service/README.md#provision-the-first-administrator) document bootstrap.

## Workflow guard proposal for Yazid

This internal contract is pending review. Proposed actions are reserve, complete and inspect for a unique Auth-generated operation UUID. Authenticate them with a dedicated Auth workload JWT restricted to a Workflow audience and guard scope. Keep them outside the Gateway. Use IDs and eligibility attributes only. Candidate reservation fields are operation UUID, staff UUID, current role, enabled state and department UUID, and their requested values.

1. Workflow locks the same eligibility boundary used by assignment. It checks the active destination department for moves or activation, rejects an unresolved `ASSIGNED` or `IN_PROGRESS` assignment that would be stranded with 409, then durably reserves the staff and department boundary. New affected assignments conflict while held. Repeating the same operation is idempotent. Reusing an ID with different data conflicts.
2. After reservation, Auth locks and rechecks its actor and target, applies the approved eligibility change, revokes refresh sessions, and records the operation ID and audit atomically. Auth reports committed or aborted only when the outcome is known.
3. Workflow releases after authoritative confirmation. If a response times out or the outcome is ambiguous, keep the reservation until recovered by operation ID. A timeout cannot authorize the write or release the reservation. Workflow owns the equivalent guard for department deactivation. Preserve assignment history and use no emergency transitions.

Agree with Yazid on the workload scope, lock order and recovery mechanism before enabling these operations. Auth currently performs no cross-service eligibility write. Downstream activation and assignment require verified live membership.

## Proposed delivery and acceptance

1. **Workflow and Gateway department administration** adds an authorized lifecycle API and audit, with disposable integration tests for historical assignments, duplicate names, manager denial and conflicts. Coordinate the department validity contract for Auth in this PR.
2. **Auth and Gateway staff administration** adds administrator provisioning, staff enrollment and membership, refresh revocation, and internal directory support. Dispose test accounts and use PostgreSQL fixtures for privilege boundaries, concurrent changes, disabled accounts and preserved history.
3. **Report category administration and initial configuration** implements the approved category writes, administrator visibility of inactive entries and the starter catalog import. Validate repeated imports and historical reports with disposable PostGIS.
4. **Workflow agent picker and Angular administration** adds the department-scoped picker and French administration screens after the provider APIs are available. Return only the minimum staff identity needed for selection. Test stale selections, loading and empty states, live role enforcement, and administrator and manager flows on the disposable browser stack. Keep strings extractable for Arabic and Darija and use direction-aware layout.

Assignment races and recovery from ambiguous outcomes belong to the coordinated Workflow guard implementation. Keep persistent projection disabled.

## Verification on December 17, 2026

| Check | Result |
| --- | --- |
| Auth from `backend/auth-service`, `.\mvnw.cmd -B -ntp -o test` | 8 passed, zero failures or skips. Disposable PostgreSQL 17.12 with temporary RSA keys covered first-admin concurrency, V3 migration and restart, invitation expiry and replay, staff privilege boundaries, live administrator checks, refresh revocation and existing authentication. |
| Gateway from `backend/api-gateway`, `.\mvnw.cmd -B -ntp -o test` | 1 passed, zero failures or skips. The isolated upstream fixture verified the public redemption route and administrator-only invitation routes alongside the existing gateway checks. |
| Hosted CI | New Auth PostgreSQL suite is mandatory. Exact-head results are recorded in the [PR checks](https://github.com/marouaneouazry/CivicSignal/pull/57/checks). |

The first local run exposed a test assertion comparing unique Problem Details trace IDs. The rerun compares the stable error contract and passed. No provisioning command or migration ran against persistent infrastructure. Workflow eligibility mutations and assignment coordination remain gated.
