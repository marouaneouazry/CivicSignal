# Issue 005 — Auth refresh rotation and logout

- Issue [#5](https://github.com/marouaneouazry/CivicSignal/issues/5).
- PR [#32](https://github.com/marouaneouazry/CivicSignal/pull/32).
- Responsible developer Marouane (@marouaneouazry). Reviewer Yazid (@yazidixon).
- Branch `feature/auth-session` from develop `8a5f52d1aa16e46e683ef53830ad74db5c90e0d0`.
- Status on December 15, 2026. PR open with Yazid's review requested. Issue #4's login dependency is merged in PR #30.

## Implementation and decisions

Auth implements the approved [API contracts](../API-CONTRACTS.md) and v2.1 §3.3. `POST /auth/refresh` rotates the presented cookie and returns the existing 200 Session DTO. `POST /auth/logout` expires the cookie, revokes the matching family when known, and returns 204 even when repeated or presented with an unknown session. The Gateway continues to expose these routes under `/api`.

Refresh and logout lock the account row before loading token state, serializing operations for that account across application instances. At PostgreSQL READ COMMITTED, a waiting request sees committed token state after it acquires the lock. Rotation marks the predecessor used and revoked and inserts a replacement in one transaction. The replacement inherits the family's original expiry. A replay revokes the family and returns an empty service result so the transaction commits before the controller returns the generic 401.

## Affected files, contracts and migrations

- In `backend/auth-service`, updated `AuthController`, `AuthRequestGuard`, `AuthService`, `AuthFailure`, `RefreshToken`, `RefreshTokenRepository` and `AccountRepository`.
- Added `AuthSessionTest`, documented endpoint integration in the Auth README and extended `.github/workflows/java.yml` to require the additional PostgreSQL report.
- Reuses Auth's existing V1–V2 schema and Session DTO. Gateway routing, the approved contract, the signing key setup and other services retain their existing configuration. There is no Flyway migration or new environment variable.

## Tests and CI

- Auth `.\mvnw.cmd -B -ntp -o verify` with the local Maven cache and disposable PostgreSQL 17.12 passed with four tests and zero skips. Tests cover registration/login, schema persistence, concurrent refresh and committed replay revocation, absolute expiry, Origin checks, invalid and disabled sessions, and idempotent logout. Two concurrent refresh requests produced one replacement row, and revocation left an independent family usable.
- The CI assertion accepted all three real Surefire reports and rejected a synthetic skipped session report. Actionlint and the migration diff check passed.
- Local runtime smoke check with `docker compose up -d --wait postgres`, a disposable signing key and isolated Auth/Eureka ports passed. Auth and Eureka health were UP and Eureka listed AUTH-SERVICE as UP.
- Hosted [Java](https://github.com/marouaneouazry/CivicSignal/actions/runs/49587115012), [Angular](https://github.com/marouaneouazry/CivicSignal/actions/runs/49587115253) and [FastAPI](https://github.com/marouaneouazry/CivicSignal/actions/runs/49587115031) checks passed for implementation commit `9fa7bed`. The [Auth job](https://github.com/marouaneouazry/CivicSignal/actions/runs/49587115012/job/152693994602) ran all four tests with zero skips, including both session cases. See [PR checks](https://github.com/marouaneouazry/CivicSignal/pull/32/checks) for the latest results.

## Security and privacy

Auth stores refresh digests only. Successful refresh and logout set the existing HttpOnly, SameSite=Lax cookie at `/api/auth`, with Secure enabled by default. Cookie-bearing refresh and logout require an allowed Origin. Generic 401 responses disclose neither session state nor refresh tokens, and session responses are non-cacheable. Refresh-family revocation does not invalidate an access token that has already been issued.

## Blockers and integration

- Start Auth with the existing `AUTH_JWT_PRIVATE_KEY_LOCATION`, datasource settings, and `AUTH_ALLOWED_ORIGINS`. Browser clients must serialize refresh requests across tabs to avoid revoking the session by replaying the predecessor.
- Future Auth account-disable and family changes must respect the same account-lock ordering. Local application health and Eureka verification are separate from the isolated PostgreSQL integration tests.
- Issue #6 remains separate. Gateway authorization, JWKS publication, resource checks and browser CORS are outside this PR.
