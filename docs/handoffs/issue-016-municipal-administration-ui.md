# Issue 16 — Municipal administration dashboard

- [Issue #16](https://github.com/marouaneouazry/CivicSignal/issues/16) and [ownership coordination](https://github.com/marouaneouazry/CivicSignal/issues/16#issuecomment-7822341613).
- Branch `codex/feature/municipal-administration-ui` started at `ca5ac15` and now incorporates `origin/develop` at `151815a`. Yazid retains dashboard ownership and is the requested reviewer.
- [Draft PR #59](https://github.com/marouaneouazry/CivicSignal/pull/59) and [hosted checks](https://github.com/marouaneouazry/CivicSignal/pull/59/checks).
- Depends on [Report #56](https://github.com/marouaneouazry/CivicSignal/pull/56), [Auth #57](https://github.com/marouaneouazry/CivicSignal/pull/57) and [Workflow #58](https://github.com/marouaneouazry/CivicSignal/pull/58).

## Implementation

- Dashboard administration routes and navigation use a restored ADMIN session. The underlying mutations and listing scope remain enforced by the owning services. Screens cover department and category editing, activation state, explicit starter catalog import, staff filters and profiles, roles, active department membership, account state, invitation management and refresh-session revocation.
- A separate `/invitation` form accepts a privately delivered code and lets invitees choose a password. Redemption stages a disabled staff account. An administrator associates it with an active department before activation. Codes are displayed transiently on issue or reissue and sent only in the redemption request body. Failed redemption clears password fields and displays Auth's generic invalid, expired or spent response.
- Assignment uses Workflow's department-scoped eligible-agent API. Normal browsing uses server pagination. Name search reads API pages within the selected department and pages the accent-insensitive results in the component. Department changes clear the selection and discard older responses. Workflow rechecks the target and its eligibility reservation before assignment.
- New French templates and administrative messages use Angular extraction markers with French as the source locale. Layout uses direction-aware spacing and collapses at mobile widths. Arabic and Darija translation catalogs remain future work.

## Dependencies and rollout

The three dependencies are merged into `develop` in the required order. Report #56 merged at `5894a66`, Auth #57 at `b89137c`, and Workflow #58 at `151815a`. Review this frontend branch after its synchronized checks. Deploy the backend routes and migrations before the dashboard. Staff activation requires the dedicated Auth eligibility workload key and enabled Workflow verifier from the [Workflow rollout handoff](issue-015-workflow-staff-eligibility.md). First-admin creation remains an operator action.

Frontend changes are confined to the dashboard and its matching Angular localization dependency. No public wire changes or database migrations originate here. The isolated browser harness lives under `infrastructure/rehearsal/` and keeps Report projection disabled. See the [rehearsal instructions](../../infrastructure/rehearsal/README.md#municipal-administration-rehearsal).

The initial rehearsal used combined scratch JARs from the dependency branches. The synchronized rehearsal packages all six JARs directly from `151815a`. The merge completed without conflicts, and the dashboard branch’s backend, environment defaults and Java CI workflow match that develop revision.

## Verification

- `npm run build` passed for the shared library, portal and dashboard. The existing portal Leaflet CommonJS warning remains.
- `npm test -- --watch=false` passed 35 tests across the workspace, including admin routing, invitation state and credential cleanup, department-scoped agent search and save controls during loading.
- Angular dashboard translation extraction passed with 143 messages.
- The complete mobile Chromium rehearsal passed against six disposable Java services, PostgreSQL/PostGIS, RabbitMQ and private MinIO. It exercised the Auth bootstrap service, department creation and lifecycle, repeatable starter import that preserved an inactive edit, staff invite/revoke/reissue/redeem, profile and role changes, active membership, admin and staff denial, scoped agent search, manager assignment, and agent start and resolution.
- A test relay withheld Workflow reservation and outcome requests in turn. The real Auth API returned 503 before changing membership when it could not reserve. When Auth committed but could not confirm the outcome, the real Workflow API excluded the reserved agent until Auth’s durable retry completed. Department deactivation returned 409 while the case was assigned and succeeded after resolution.
- The first browser attempts exposed a save-during-load race and fixture timing around manual review. The controls now wait for their initial load, and the rehearsal retries only the server’s specific not-yet-elapsed response. The final rehearsal kept `REPORT_PROJECTION_ENABLED=false` and used no persistent services.

### Synchronized verification

- `npm run build` and `npm test -- --watch=false` passed again after the merge. All 35 Angular tests passed with zero skips.
- `infrastructure/rehearsal/administration.py` passed with all six backend JARs packaged from `151815a` and the synchronized dashboard and portal builds. The mobile Chromium run verified first-admin bootstrap, department editing and activation, staff invitations and role changes, membership and activation, starter category import and editing, the department-scoped picker, manager assignment, and agent resolution. It exercised authorization denials, a 409 on an unresolved assignment, and recovery from interrupted Auth-to-Workflow reservation and completion calls.
- The rehearsal ran against newly created PostgreSQL/PostGIS, RabbitMQ and private MinIO resources. It kept Report projection disabled and cleaned up the disposable resources at exit. [Hosted checks](https://github.com/marouaneouazry/CivicSignal/pull/59/checks)
