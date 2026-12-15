# Issue 006 — Gateway and service authorization

- Issue [#6](https://github.com/marouaneouazry/CivicSignal/issues/6).
- PR [#33](https://github.com/marouaneouazry/CivicSignal/pull/33).
- Responsible developer Marouane (@marouaneouazry). Reviewer Yazid (@yazidixon).
- Branch `feature/authorization` from develop `fdb45aa7c5bc8eb87ce3133ec0be7810897e411d`.
- December 15, 2026. Issue #5 is integrated through merged PR #32. PR #33 is open with Yazid's review requested.

## Implementation and decisions

The Gateway and four Java business services independently verify RS256 access tokens, select the verification key by `kid`, and validate issuer, audience and expiry. Verification allows 30 seconds of clock skew and requires a UUID subject and recognized roles. The Gateway enforces the v2.1 role matrix in the approved [API contracts](../API-CONTRACTS.md). Each business service applies its corresponding role rules. Auth publishes public keys at its service-local JWKS endpoint. Its `GET /users/me` resolves the account from the verified subject.

## Affected files, contracts and migrations

- Gateway Maven dependencies, application configuration, route authorization and HTTP integration test.
- Auth Maven dependencies, key configuration, JWKS and identity controller, account lookup, Problem Details handler, PostgreSQL-backed login test and setup guide.
- Report, Workflow and Notification Maven dependencies and individual servlet authorization configurations.
- Root README and this handoff. Existing REST and event contracts, Flyway migrations and database ownership continue to apply.

## Tests and CI

- Local `mvnw.cmd -B -ntp verify` passed in all six Java projects. Gateway HTTP integration ran one test without skips. It exercises trusted tokens, forged signatures, invalid claims or algorithm, expiry, 401/403, identity header stripping, refresh forwarding and CORS through a running Gateway with local JWKS and upstream fixtures.
- Auth `verify` ran four tests with disposable PostgreSQL 17.12 and zero skips. The suite covers JWKS public key verification, caller-scoped profile resolution, direct service role enforcement, schema, login and refresh/logout behavior.
- Local runtime smoke checks used the Compose PostgreSQL instance and disposable signing keys. Auth and Eureka reported UP and Auth registered with Eureka. A separate smoke check verified four service health endpoints and nine direct HTTP responses across Report, Workflow and Notification using Auth's JWKS.
- All nine hosted checks passed on implementation commit `b04d483`. The [Java run](https://github.com/marouaneouazry/CivicSignal/actions/runs/49591519742) includes the [Gateway HTTP test](https://github.com/marouaneouazry/CivicSignal/actions/runs/49591519742/job/152709929670) and the [Auth PostgreSQL job](https://github.com/marouaneouazry/CivicSignal/actions/runs/49591519742/job/152709926799). The Auth job verified all four tests across three required reports with zero skips. [Angular](https://github.com/marouaneouazry/CivicSignal/actions/runs/49591519703), [FastAPI](https://github.com/marouaneouazry/CivicSignal/actions/runs/49591519955), and GitGuardian also passed. See the [PR checks](https://github.com/marouaneouazry/CivicSignal/pull/33/checks) for the current head.

## Security and privacy

Protected requests use Problem Details with 401 for invalid credentials and 403 for an authenticated caller without the required role. Auth's existing cookie and Origin handling applies to the public auth routes. Gateway CORS permits only configured origins with credentials and supports bearer authentication and the SSE reconnect header. The Gateway discards client-supplied identity headers. Signing keys stay in Auth. The JWKS can include a retiring public key for the contract-defined rollover window.

## Blockers and integration

Configure the same issuer and audience for all verifiers, and a trusted Auth `AUTH_JWKS_URI` for the Gateway, Report, Workflow and Notification. Follow the [Auth setup guide](../../backend/auth-service/README.md) for key rollover and browser origins.

Future Report, Workflow and Notification handlers must enforce report ownership, assignment and department scope, or notification recipient scope against their own data. Report must use the contract's 404 response for cross-citizen lookups. `/reports/nearby` is denied until the internal AI workload identity and the endpoint are implemented. Yazid should review route policy and downstream ownership requirements in the PR.
