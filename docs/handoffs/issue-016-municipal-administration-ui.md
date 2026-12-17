# Issue 16 — Municipal administration dashboard

- [Issue #16](https://github.com/marouaneouazry/CivicSignal/issues/16) and [ownership coordination](https://github.com/marouaneouazry/CivicSignal/issues/16#issuecomment-7822341613).
- Branch `codex/feature/municipal-administration-ui` starts from `origin/develop` at `ca5ac15`. Yazid retains dashboard ownership and is the requested reviewer.
- Depends on [Report #56](https://github.com/marouaneouazry/CivicSignal/pull/56), [Auth #57](https://github.com/marouaneouazry/CivicSignal/pull/57) and [Workflow #58](https://github.com/marouaneouazry/CivicSignal/pull/58).

## Implementation

- Dashboard administration routes and navigation use a restored ADMIN session. The underlying mutations and listing scope remain enforced by the owning services. Screens cover department and category editing, activation state, explicit starter catalog import, staff filters and profiles, roles, active department membership, account state, invitation management and refresh-session revocation.
- A separate `/invitation` form accepts a privately delivered code and lets invitees choose a password. Redemption stages a disabled staff account. An administrator associates it with an active department before activation. Codes are displayed transiently on issue or reissue and sent only in the redemption request body. Failed redemption clears password fields and displays Auth's generic invalid, expired or spent response.
- Assignment uses Workflow's department-scoped eligible-agent API. Normal browsing uses server pagination. Name search reads API pages within the selected department and pages the accent-insensitive results in the component. Department changes clear the selection and discard older responses. Workflow rechecks the target and its eligibility reservation before assignment.
- New French templates and administrative messages use Angular extraction markers with French as the source locale. Layout uses direction-aware spacing and collapses at mobile widths. Arabic and Darija translation catalogs remain future work.

## Dependencies and rollout

Review and merge #56 and #57 first. Synchronize and reverify #58 after #57 lands, then merge #58. After all three dependencies are in `develop`, synchronize this frontend branch and rerun the browser rehearsal before its merge. Deploy the backend routes and migrations before the dashboard. Staff activation requires the dedicated Auth eligibility workload key and enabled Workflow verifier from the [Workflow rollout handoff](issue-015-workflow-staff-eligibility.md). First-admin creation remains an operator action.

Frontend changes are confined to the dashboard and its matching Angular localization dependency. No public wire changes or database migrations originate here. The isolated browser harness lives under `infrastructure/rehearsal/` and keeps Report projection disabled. See the [rehearsal instructions](../../infrastructure/rehearsal/README.md#municipal-administration-rehearsal).

## Verification

- `npm run build` passed for the shared library, portal and dashboard. The existing portal Leaflet CommonJS warning remains.
- `npm test -- --watch=false` passed 35 tests across the workspace, including admin routing, invitation state and credential cleanup, department-scoped agent search and save controls during loading.
- Angular dashboard translation extraction passed with 143 messages.
