# Issue 012 — Citizen portal live identity

- Issue [#12](https://github.com/marouaneouazry/CivicSignal/issues/12).
- PR [#44](https://github.com/marouaneouazry/CivicSignal/pull/44) is open against `develop` with Yazid's review requested.
- Responsible developer Marouane. Reviewer Yazid (@yazidixon).
- Branch `feature/portal-session` from `5c318aa1d973ed51173467ac05dd56600a3a0570`. Auth rotation and Gateway verification from PRs #32 and #33 are on develop.

## Implementation and decisions

The French registration and login forms follow v2.1 D3, EF01, CU-01 and the [approved API contract](../API-CONTRACTS.md). Registration posts to the Gateway, presents field and duplicate-account errors, and sends the citizen to sign-in after success. Login and cookie-backed refresh verify an enabled `CITIZEN` profile with `GET /users/me` before exposing the session in the UI.

The portal uses the dashboard's in-memory token and single-refresh pattern. A portal interceptor attaches the bearer only to that app's Gateway API, excludes auth operations, and retries a challenged request once. Protected routes wait for restoration, then use a redirect limited to known portal paths. Auth operations are serialized in a tab and across same-origin portal tabs when Web Locks are available. Logout clears the local session immediately and queues server revocation behind any in-flight rotation. A failed revocation is visible and retryable.

## Affected files, contracts and migrations

Portal account template and component, navigation, auth service, interceptor, guards, and HTTP/router tests. Angular CI now runs the portal suite along with shared and dashboard suites. Root README documents setup. Existing Auth, Gateway, and dashboard code provide the same public contracts and require no migration. The protected report pages retain their existing demo behavior for Issue #13.

## Tests and CI

- `npm run build` passed for shared, portal and dashboard. The build emitted the existing Leaflet CommonJS advisory.
- `npm test -- portal --watch=false` passed eight tests, `npm test -- shared --watch=false` passed one, and `npm test -- dashboard --watch=false` passed three. Portal tests use Angular's HTTP testing backend and router harness. They cover form validation, failed credentials, network failure, registration, login, restoration, role and enabled checks, concurrent 401s, refresh refusal, expired retries, logout, and logout racing an active refresh.
- A headless Edge smoke test ran the production portal build against the real Auth and Gateway applications with disposable PostgreSQL. It verified client validation, registration, invalid credentials, guarded navigation, Secure HttpOnly cookie rotation after reload, logout revocation, post-logout denial and empty browser storage. The isolated Gateway used a direct Auth route.
- Actionlint and the staged audit passed. All ten checks passed for implementation commit `ee88a79`, and the [Angular job](https://github.com/marouaneouazry/CivicSignal/actions/runs/49658666020/job/152950974365) ran all eight portal tests. See the [PR checks](https://github.com/marouaneouazry/CivicSignal/pull/44/checks) for the current head.

## Security and privacy

The access token lives in memory. The browser handles the HttpOnly cookie in credentialed login, refresh and logout requests. The portal never receives the refresh secret through client code. Role and enabled checks use the server profile. No tokens, secrets or credentials are logged or placed in client storage.

## Blockers and integration

Local Identity requires Auth, Eureka, PostgreSQL and the Gateway, with `http://localhost:4200` allowed by Auth and Gateway. Deployed clients use same-origin `/api`. Web Locks are scoped to the portal's origin. Use separate browser profiles when running separate identities in the local portal and dashboard, which use different origins and can share the Gateway cookie. If server revocation fails, a reload may restore the still-valid cookie until a successful logout.
