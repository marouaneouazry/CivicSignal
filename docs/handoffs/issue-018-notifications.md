# Issue 018 — Notifications and SSE

- Issue: https://github.com/marouaneouazry/CivicSignal/issues/18
- PR: https://github.com/marouaneouazry/CivicSignal/compare/develop...feature/notifications
- Yazid; reviewer Marouane. Base ea9a7a8aacb529b8a221dba72946b336bee5e1c9, branch feature/notifications.
- Status: proposed implementation, 2026-12-15.

## Implementation
Architecture v2.1 D8, EF13, §3.3–3.4; approved API contracts. PostgreSQL Flyway V1 creates preferences, recipient notifications, processed event IDs, durable attempts and email delivery. Consume Notification queue using #11 broker confirmations, two delayed retries (three total attempts), transactional dedupe; status events notify citizen owner only; assignment events notify assigned agent. Other subscribed events are recognized and deduplicated without additional citizen alerts. List/filter/page, idempotent read, preferences and authenticated SSE by recipient. UUID Last-Event-ID is checked against recipient; invalid/foreign cursor returns 409; replay retained IN_APP records; heartbeat and expiry closure. Email uses preferences at creation and delivery; durable claim, bounded retry on known connection failure, ambiguous outcomes quarantined, no email content/address stored beyond notification message. No broker event originates from Notification.

## Files/contracts/migrations
Notification service Maven, migration, controller, service, messaging, tests; Java CI requires integration test. Add isolated conditional internal GET /internal/notification/recipient/{id} in Report (reportId,userId) and GET /internal/notification/contact/{id} in Auth (id,enabled,email), independent RS256 workload security, distinct scopes: Report audience civicsignal-report-notification + recipient:read; Auth audience civicsignal-auth-notification + contact:read. No gateway exposure or existing user route changes. Coordinate additions in #18 comment with Marouane. No Report business data changes, no shared Angular edits.

## Setup and security
Generate a dedicated RSA JWK key pair outside Git; give Notification NOTIFICATION_DIRECTORY_PRIVATE_JWK_FILE, Auth and Report NOTIFICATION_DIRECTORY_PUBLIC_JWK_FILE and CIVICSIGNAL_NOTIFICATION_DIRECTORY_ENABLED=true. Set NOTIFICATION_AUTH_URL and NOTIFICATION_REPORT_URL as internal URLs; enable RABBITMQ_ENABLED only after topology and credentials are provisioned. Set NOTIFICATION_EMAIL_ENABLED=true for SMTP testing; SMTP_HOST, SMTP_PORT (default 1025), SMTP_FROM, optional SMTP_USERNAME, SMTP_PASSWORD, SMTP_STARTTLS_REQUIRED=true for production relay. Default preferences in-app true/email false. Production TLS, broker permissions and signing-key lifecycle required. No secret keys/data committed; no access tokens in SSE URLs or event payloads; no event body logging.

## Tests and CI
New PostgreSQL/RabbitMQ integration with signed JWTs, signed directory stub, dedupe, scoped list/read, preference and SSE replay/cursor, actual SMTP socket delivery. Local workspace not Git checkout; Docker engine unavailable; hosted CI required. No local service smoke tests claimed. Verify CI and update PR with results.
 
## Blockers / integration
UI clients still need authenticated fetch, bounded reconnect and list refresh on invalid cursor; separate coordinated browser task. Staff notification policy for AI/validation/duplicate events not specified beyond not duplicating citizen alerts; no invented recipients. New workload lookups require owner review and key deployment. SMTP disconnect after acceptance requires manual reconciliation; no exactly-once SMTP guarantee. Report projection and staff report access remain separate. Full stack tests with actual Auth/Report directory endpoints and browser reconnect pending. No merge automatically.
