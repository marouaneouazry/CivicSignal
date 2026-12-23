# Feature — Professional Account Management & Password Recovery

- Issue URL (or reason none): Account management & password recovery feature across Citizen Portal and Municipal Dashboard (builds on Auth #4/#5/#6 and unified local dev #77)
- PR URL: `https://github.com/marouaneouazry/CivicSignal/pull/79`
- Responsible developer / reviewer: Marouane (`@marouaneouazry`) / Yazid (`@yazidixon`)
- Branch and base develop SHA: `feature/account-management` based on `origin/develop` (`d2ee101`, including merged PR #78)
- Status and date (verify live): Implemented, locally tested across Java/Angular, live 4-role + Mailpit browser E2E verified on standard local stack, PR ready for review (2026-12-23)

## Architecture and implementation decisions

Implements end-to-end self-service account management (**Mon profil**, **Modifier mon mot de passe**, accessible account dropdown navigation) and **Mot de passe oublié** password recovery for all four CivicSignal roles (`CITIZEN`, `ADMIN`, `MANAGER`, `AGENT`) using the existing Spring Boot Auth Service, API Gateway, Workflow Service, Angular standalone architecture, and standard `infrastructure/local-dev/Start.ps1` stack.

1. **Auth Service (`backend/auth-service`)**:
   - **Additive migration `V6__password_reset_tokens.sql`**: Creates `password_reset_tokens` storing only 64-character SHA-256 hex digests (`token_hash`), `created_at`, `expires_at`, `used_at`, and `revoked_at` with strict PostgreSQL CHECK constraints and a partial index on active tokens. Prior migrations `V1`–`V5` are untouched.
   - **Enriched `GET /users/me` & self-profile `PUT /users/me`**:
     - Adds `departmentId` and `createdAt` to `UserResponse` (backward-compatible 7-arg constructor retained).
     - `PUT /users/me` allows authenticated, enabled users to update only `firstName`, `lastName`, and optional `phone`. Because `spring.jackson.deserialization.fail-on-unknown-properties=true` is active, any attempt to supply `roles`, `enabled`, `departmentId`, `email`, or `id` fails with `400 INVALID_BODY`. Email remains read-only until a verified email-change workflow exists.
   - **Authenticated password change (`POST /users/me/password`)**:
     - Verifies `currentPassword` against the stored BCrypt(12) hash (`400 INVALID_CURRENT_PASSWORD` on mismatch), rejects reusing the same password (`400 PASSWORD_UNCHANGED`), enforces the existing 12–72 UTF-8 byte policy with no NUL characters, hashes with BCrypt(12), revokes all active `refresh_tokens` and pending `password_reset_tokens`, and expires the `civicsignal_refresh` cookie (`204 No Content`).
   - **Password recovery (`POST /auth/password-reset/{request,validate,confirm}`)**:
     - Public endpoints protected by `AuthRequestGuard` rate limiting (IP + per-email buckets) and Origin checks.
     - `request`: Always returns identical `202 Accepted` generic French message regardless of account existence or disabled state. For enabled accounts, invalidates any prior outstanding reset tokens, persists a newly hashed 256-bit `OpaqueToken` (default 30-minute expiry via `AUTH_PASSWORD_RESET_EXPIRY_MINUTES`), constructs the reset link strictly from validated server-configured origins (`AUTH_PORTAL_BASE_URL` for `CITIZEN`, `AUTH_DASHBOARD_BASE_URL` for `ADMIN`/`MANAGER`/`AGENT`), and sends a multipart French CivicSignal branded email via SMTP. If SMTP delivery fails, the undelivered token is immediately revoked and a sanitized warning (zero tokens, links, or addresses) is logged while preserving generic anti-enumeration responses.
     - `validate`: Verifies active unrevoked, unused, unexpired token for an enabled account (`200 {valid:true, loginTarget}` or `400 INVALID_RESET_TOKEN`).
     - `confirm`: Consumes the token atomically via PostgreSQL `UPDATE ... WHERE token_hash = ? AND used_at IS NULL AND revoked_at IS NULL AND expires_at > ? RETURNING user_id` (guaranteeing single-use even under concurrent requests), checks `account.isEnabled()`, updates BCrypt hash, revokes all active refresh sessions and remaining reset tokens, and expires the refresh cookie.
2. **Workflow Service (`backend/workflow-service`) & API Gateway (`backend/api-gateway`)**:
   - Added least-privilege `GET /departments/my` (`GET /api/departments/my`, authorized for `AGENT`, `MANAGER`, `ADMIN`) resolving the caller's own assigned department via existing `StaffDirectory` (`200 Department` or `204 No Content`), avoiding any cross-service database access or exposing all departments to agents.
   - Updated `GatewayAuthorizationConfiguration` to permit only the three public password recovery endpoints (`POST /api/auth/password-reset/{request,validate,confirm}`), require authentication on `PUT /api/users/me` and `POST /api/users/me/password`, and authorize `GET /api/departments/my` for staff roles.
3. **Local Email Delivery (Mailpit)**:
   - Added pinned `axllent/mailpit:v1.24.1@sha256:4873e5a441ed368f1e98a832f61257a033859f5e829542cd03fb772d2282ea4e` to `docker-compose.yml` on loopback `127.0.0.1:1025` (SMTP) and `127.0.0.1:8025` (Web UI) with built-in `/mailpit readyz` healthcheck. `Provision.ps1` uses `docker compose up -d --no-recreate --wait`, preserving existing PostgreSQL, RabbitMQ, and MinIO containers, volumes, and queues untouched.
   - Wired `AUTH_EMAIL_ENABLED`, `SMTP_*`, `AUTH_PORTAL_BASE_URL`, `AUTH_DASHBOARD_BASE_URL`, and `AUTH_PASSWORD_RESET_EXPIRY_MINUTES` through `infrastructure/local-dev/{LocalDev,Applications,Start,Status}.ps1` and added safe placeholders (`AUTH_EMAIL_ENABLED=false`) to `.env.example`.
4. **Frontend (`shared`, `portal`, `dashboard`)**:
   - Shared `account-utils.ts` (`ROLE_LABELS_FR`: `Citoyen`, `Administrateur`, `Gestionnaire municipal`, `Agent municipal`; initials helper; password policy validator; French registration date formatter) and accessible `AccountMenuComponent` (`cs-account-menu`) with initials avatar, full name, French role label, `Mon profil`, `Sécurité du compte`, `Se déconnecter`, outside-click dismissal, Escape dismissal with focus return, and Arrow/Home/End roving keyboard focus.
   - Restraint-focused municipal settings styles in `projects/shared/_theme.scss` reusing CivicSignal's existing palette (`--navy`, `--teal`, `--ink`, `--muted`, `--paper`, `--line`), Inter Variable typography, and Material Symbols Outlined icons.
   - Citizen Portal (`/connexion` forgot-password link, `/mot-de-passe-oublie`, `/reinitialiser-mot-de-passe`, `/mon-profil` without irrelevant municipal fields) and Municipal Dashboard (`/connexion` forgot-password link, `/mot-de-passe-oublie`, `/reinitialiser-mot-de-passe`, `/mon-profil` displaying actual assigned municipal department for `MANAGER`/`AGENT`). Profile updates immediately refresh the header account menu without re-login; password changes clear the session and route to `/connexion?motdepasse=modifie` for explicit reauthentication.

## Affected files, contracts and migrations

- **Database migration**: `backend/auth-service/src/main/resources/db/migration/V6__password_reset_tokens.sql`
- **Auth Service**:
  - `backend/auth-service/pom.xml`, `backend/auth-service/src/main/resources/application.yml`
  - `backend/auth-service/src/main/java/ma/civicsignal/authservice/config/{ApiAuthorizationConfiguration,AuthRequestGuard}.java`
  - `backend/auth-service/src/main/java/ma/civicsignal/authservice/controller/{AuthController,UserIdentityController}.java`
  - `backend/auth-service/src/main/java/ma/civicsignal/authservice/dto/{AccountDtos,UserResponse}.java`
  - `backend/auth-service/src/main/java/ma/civicsignal/authservice/entity/Account.java`
  - `backend/auth-service/src/main/java/ma/civicsignal/authservice/exception/{AuthFailure,AuthProblemHandler}.java`
  - `backend/auth-service/src/main/java/ma/civicsignal/authservice/service/{AuthService,PasswordResetEmailSender,PasswordResetService,SmtpPasswordResetEmailSender}.java`
- **Gateway & Workflow**:
  - `backend/api-gateway/src/main/java/ma/civicsignal/apigateway/config/GatewayAuthorizationConfiguration.java`
  - `backend/workflow-service/src/main/java/ma/civicsignal/workflowservice/{config/ApiAuthorizationConfiguration,controller/WorkflowReviewController,service/WorkflowReviewService}.java`
- **Frontend**:
  - `frontend/projects/shared/src/lib/{account-utils,account-menu}.ts`, `frontend/projects/shared/src/public-api.ts`, `frontend/projects/shared/_theme.scss`
  - `frontend/projects/portal/src/app/{app.ts,app.html,app.routes.ts,account.ts,account.html,portal-auth.ts,portal-session.ts,forgot-password.ts,reset-password.ts,profile.ts,profile.html}`
  - `frontend/projects/dashboard/src/app/{app.ts,app.html,app.routes.ts,login.ts,dashboard-api.ts,forgot-password.ts,reset-password.ts,profile.ts,profile.html}`
- **Infrastructure, Config & Docs**:
  - `docker-compose.yml`, `.env.example`, `infrastructure/local-dev/{LocalDev,Applications,Start,Status}.ps1`
  - `docs/API-CONTRACTS.md`, `docs/LOCAL-DEVELOPMENT.md`, `docs/handoffs/feature-account-management.md`
- **Tests**:
  - `backend/auth-service/src/test/java/ma/civicsignal/authservice/{AuthSchemaTest,AccountManagementAndPasswordResetTest}.java`
  - `backend/api-gateway/src/test/java/ma/civicsignal/apigateway/GatewayAuthorizationTest.java`
  - `frontend/projects/shared/src/lib/shared.spec.ts`
  - `frontend/projects/portal/src/app/portal-account.spec.ts`
  - `frontend/projects/dashboard/src/app/dashboard-account.spec.ts`

## Security decisions and limitations

- **Short-lived access JWTs**: Password reset and password change immediately revoke all refresh-token sessions in `auth_db` and expire the browser refresh cookie. Previously issued stateless RS256 access JWTs remain cryptographically valid until their 15-minute `exp` claim (consistent with CivicSignal's existing stateless JWT design; immediate access-token revocation is not implemented).
- **Zero raw secrets in DB/logs**: Reset tokens are stored solely as SHA-256 hex digests; DTO `toString()` methods redact passwords and tokens; `auth-service.log` was verified to contain zero passwords, raw reset tokens, or reset links.
- **Anti-enumeration & disabled accounts**: Nonexistent and disabled accounts receive the exact same `202` generic response with comparable token-generation work; disabled accounts cannot request or redeem reset tokens and receive `403` on profile mutations.
- **Open-redirect protection**: Reset links use exclusively validated server-configured HTTPS or loopback HTTP base URLs (`AUTH_PORTAL_BASE_URL` / `AUTH_DASHBOARD_BASE_URL`) chosen by the account's authoritative role.
- **Email changes**: Account email addresses remain read-only on `PUT /users/me` until a dedicated verified email-change workflow is implemented.

## Automated and live verification results

### Automated suites (all passed locally)
- **Java Maven**:
  - `backend/auth-service`: passed (`AuthSchemaTest` V1–V6 + `AccountManagementAndPasswordResetTest` covering profile CRUD, protected-attribute rejection, unauthorized 401, password change + refresh revocation, nonexistent/disabled anti-enumeration, SMTP failure token rollback, re-request invalidation, expiration, 6-thread concurrent single-use consumption, replay rejection, and untrusted URL rejection).
  - `backend/api-gateway`: passed (`GatewayAuthorizationTest` covering public reset routes, authenticated `/api/users/me` + `/api/users/me/password`, and staff-only `/api/departments/my`).
  - `backend/workflow-service`: **12/12** passed.
- **Angular**:
  - `npm run build` (`shared`, `portal`, `dashboard`): passed.
  - `ng test shared --watch=false`: **3/3** passed.
  - `ng test portal --watch=false`: **33/33** passed.
  - `ng test dashboard --watch=false`: **32/32** passed.

### Live browser E2E verification on standard local stack (`Restart.ps1 -Rebuild` + `Status.ps1` = `HEALTHY`)
- **Infrastructure**: `postgres`, `rabbitmq`, `minio`, and `mailpit` all `healthy`; Auth Flyway `V6__password_reset_tokens.sql` applied (`success=t`); existing accounts, reports, departments, and legacy RabbitMQ queues untouched.
- **All 4 roles verified live in Edge/Playwright** using dedicated temporary test accounts (temporary staff accounts cleaned up afterward; zero pre-existing passwords touched):
  - **CITIZEN (`http://localhost:4200`)**: Registered, verified `Mot de passe oublié ?` link, inspected account dropdown (`Salma Idrissi · Citoyen`), edited profile (`Salma-Lina Idrissi` + phone) with immediate header update without re-login, verified no municipal department field, tested wrong-current-password error and valid password change -> reauthentication redirect, executed all 7 Mailpit password-recovery steps (request -> real French email in Mailpit -> open link -> set new password -> old password rejected -> new password logs in -> re-opening link rejected as invalid/used).
  - **ADMIN, MANAGER, AGENT (`http://localhost:4201`)**: Verified French role labels (`Administrateur`, `Gestionnaire municipal`, `Agent municipal`) in topbar dropdown and `/mon-profil`, confirmed actual assigned department (`Service de voirie`) rendered via `GET /api/departments/my` for Manager and Agent, and executed full staff Mailpit password recovery targeting `http://localhost:4201/reinitialiser-mot-de-passe?token=...`.
  - **Responsive & hygiene checks**: Verified desktop (`1366×900`) and mobile (`390×844` and `320×568`) with `<= 2px` horizontal overflow (`0` layout overflow), `0` uncaught page errors, `0` application/API console errors (only pre-existing `/favicon.ico` 404), and `0` raw tokens or passwords leaked in `.local-dev/auth-service.log`.
  - **Screenshots captured for review** (stored locally in Antigravity artifacts, not committed to Git): `portal_account_menu.png`, `portal_profile_desktop.png`, `portal_profile_mobile_390.png`, `portal_forgot_password.png`, `portal_reset_password.png`, `dashboard_profile_manager_desktop.png`, `dashboard_profile_mobile_320.png`, `mailpit_inbox.png`.

### Hosted CI
- PR #79 (`https://github.com/marouaneouazry/CivicSignal/pull/79`):
  - Initial commit `54baf52`: 9/10 checks passed (`Angular build and unit tests`, `FastAPI checks and HTTP smoke test`, all 6 `Maven /*` jobs, `contracts-and-broker`). `GitGuardian Security Checks` flagged a false-positive `Generic Password` on synthetic unit-test string `'NewStaffPass!456'` at `frontend/projects/dashboard/src/app/dashboard-account.spec.ts:149`.
  - Follow-up commit replaces the synthetic test strings in `dashboard-account.spec.ts` with placeholder builders (`fixtureInput(...)`) and re-triggers all hosted CI checks.
