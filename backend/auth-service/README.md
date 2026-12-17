# Auth Service

Auth uses its configured `auth_db` datasource for Flyway and JPA. Start PostgreSQL with the repository Compose configuration and configure the local environment as described in the [root README](../../README.md). Flyway applies migrations on startup and Hibernate validates the result.

| Migration | Purpose |
| --- | --- |
| `V1__create_auth_schema.sql` | Creates accounts, roles, account-role associations, and refresh tokens. A generated email key enforces uniqueness after case folding and trimming spaces. Department IDs are logical references to Workflow. |
| `V2__seed_auth_roles.sql` | Seeds the four role names from architecture v2.1. |

The database accepts BCrypt password hashes and lowercase hex SHA-256 digests for opaque refresh tokens. Login starts a refresh family with an absolute seven-day lifetime. Refresh rotates within that lifetime. Reuse of a rotated token and logout revoke the affected family. The account-disable API remains follow-up work.

## Local signing configuration

Auth requires an RSA private key in unencrypted PKCS#8 PEM format, at least 2048 bits. Mount it from a secret store in production or keep it in a private location outside the repository for local development. Keep the same key across restarts. The access token uses RS256 and a key ID derived from the public key thumbprint.

| Variable | Local configuration |
| --- | --- |
| `AUTH_DB_USER`, `AUTH_DB_PASSWORD` | Existing Auth database credentials from the root local `.env`. |
| `AUTH_JWT_PRIVATE_KEY_LOCATION` | Required Spring resource URI, for example `file:///C:/Users/you/.civicsignal/auth-private.pem`. |
| `AUTH_JWT_ISSUER` | Defaults to `http://localhost:8080/api/auth`. Configure a stable issuer per environment. |
| `AUTH_JWT_AUDIENCE` | Defaults to `civicsignal-api`. |
| `AUTH_JWKS_URI` | Gateway, Report, Workflow and Notification use this trusted Auth URL. Defaults to `http://127.0.0.1:8081/.well-known/jwks.json`. Configure an HTTPS endpoint on the private service network for deployed environments. |
| `AUTH_JWT_RETIRED_PUBLIC_KEYS` | Optional comma-separated Spring resource URIs for retiring RSA public keys in X.509 PEM format. |
| `AUTH_ALLOWED_ORIGINS` | Comma-separated browser origins. Defaults to the local portal and dashboard origins on ports 4200 and 4201. |

Auth publishes only public verification material at its service-local `GET /.well-known/jwks.json` endpoint. On planned rollover, configure the previous public key alongside the new signing key for at least 15 minutes and 30 seconds after the last token was signed with the previous key. Keep the issuer and audience stable across verifiers. Keep signing key files private.

Pass the access token as `Authorization: Bearer <access-token>` to `GET /api/users/me`. Auth resolves the user from the verified token subject. Protected requests return `401` for missing or invalid credentials and `403` when an authenticated role lacks access. Configure the same explicit `AUTH_ALLOWED_ORIGINS` for the Gateway and Auth. The Gateway supports credentialed preflights for the portal and dashboard, including the `Last-Event-ID` header used by notification clients.
| `AUTH_REFRESH_COOKIE_SECURE` | Defaults to `true`. Use `false` only for local HTTP browser testing. |

Generate a development key once with OpenSSL from PowerShell. Restrict access to the directory to your account.

```powershell
$keyDir = Join-Path $env:USERPROFILE '.civicsignal'
$keyFile = Join-Path $keyDir 'auth-private.pem'
New-Item -ItemType Directory -Force $keyDir | Out-Null
if (-not (Test-Path $keyFile)) {
  openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out $keyFile
}
$env:AUTH_JWT_PRIVATE_KEY_LOCATION = ([uri](Resolve-Path $keyFile).Path).AbsoluteUri
.\mvnw.cmd spring-boot:run
```

## Endpoints

Use `/api/auth/register` and `/api/auth/login` through the Gateway. Direct local Auth paths omit `/api`. Send JSON with `Content-Type: application/json`.

- **Register** takes `email`, `password`, `firstName`, `lastName`, and optional `phone`. Passwords require at least 12 characters and at most 72 UTF-8 bytes. Success returns `201` with the normalized account email and the `CITIZEN` role. A duplicate returns `409`.
- **Login** takes `email` and `password`. Success returns `200` with `accessToken`, `tokenType: "Bearer"`, and `expiresIn: 900`. The refresh value is delivered only through an HttpOnly, SameSite=Lax cookie scoped to `/api/auth`, with the Secure setting above. Wrong passwords, unknown emails and disabled accounts share the same `401` response.
- **Refresh** takes no body or bearer token. Send the refresh cookie and an Origin from `AUTH_ALLOWED_ORIGINS`. Success returns the login response shape and a replacement cookie whose lifetime ends at the original session expiry. Invalid, expired, disabled-account or replayed sessions return generic `401` Problem Details. Replay revokes the family before returning the error. Serialize browser refresh requests, including across tabs, because reusing the previous cookie revokes the newly rotated session too.
- **Logout** takes no body or bearer token. When a refresh cookie is present, send an allowed Origin. Success returns `204`, revokes the corresponding family if known, and expires the cookie. Repeated logout, an unknown cookie and requests without a cookie are safe. Access JWTs can remain valid until their 15-minute expiry.
- Validation and authentication errors use `application/problem+json`. The service enforces an Origin allowlist when an Origin header is present. A per-process guard limits each direct peer to five registration and ten login attempts per minute. It ignores forwarding headers. Trusted client-level throttling and browser CORS through the Gateway are follow-up integration work.

Run `./mvnw verify` on Linux/macOS or `.\mvnw.cmd verify` on Windows. Integration tests use disposable PostgreSQL 17.12 containers and temporary test keys. They cover migrations, Auth HTTP behavior, token verification after restart, health, and refresh and logout behavior. CI fails if any Auth PostgreSQL test report is missing, empty or skipped.

## Provision the first administrator

Use an interactive terminal on a trusted host with the target `auth_db` connection and Auth signing-key location configured in the environment. Confirm the target database before running the command. Startup applies the service's Flyway migrations.

```powershell
.\mvnw.cmd -B -ntp package
java -jar target/auth-service-0.1.0-SNAPSHOT.jar bootstrap-admin
```

The command prompts for email, name and password twice with input hidden. It creates one active administrator and records an audit entry. Concurrent attempts are serialized in PostgreSQL. Any existing administrator, including a disabled one, stops provisioning. An existing account with the same email cannot be adopted by this command. The command exits after provisioning and does not start an HTTP listener or register with Eureka.

## Municipal staff administration

An active administrator can issue a MANAGER or AGENT invitation through `POST /api/users/invitations`. Copy the returned token to a trusted private channel. An invitee chooses a password and redeems the token in the JSON body of `POST /api/auth/invitations/accept`. Invitations expire after 24 hours and may be revoked or reissued until redeemed. Staff accounts created this way are disabled with no department until the Workflow safeguards are available. The API records invitation, profile and session actions in the Auth audit table.

An administrator can select an active department while the staff account is disabled, then activate it. Configure `AUTH_WORKFLOW_URL` and `AUTH_ELIGIBILITY_PRIVATE_JWK_FILE` after enabling the matching Workflow verifier. Use a dedicated workload key with restricted file permissions. Auth accepts HTTPS origins and local HTTP at `localhost`, `127.0.0.1` or `[::1]`. Invalid origins stop Auth startup. Role, department and enabled-state changes return 503 when a reservation cannot be obtained. Unresolved assignments and competing staff mutations return 409. See the [Auth API contracts](../../docs/API-CONTRACTS.md#auth) and [rollout and recovery instructions](../../docs/handoffs/issue-015-workflow-staff-eligibility.md).
