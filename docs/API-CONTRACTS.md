# CivicSignal API and integration contracts

**Approved contract baseline for [Issue #2](https://github.com/marouaneouazry/CivicSignal/issues/2) · December 14, 2026**

Marouane approved the architecture and implementation decisions under the decision-making authority Yazid delegated to him, as confirmed by Marouane. This records decision approval. GitHub pull request review is a separate step.

[Architecture v2.1](CivicSignal_Conception_UML_Architecture_PFA_EMSI.pdf) controls. [Requirements v2.0](CivicSignal_Cahier_des_charges_PFA_EMSI%20%281%29.pdf) provide context. The [Gateway configuration](../backend/api-gateway/src/main/resources/application.yml) declares route prefixes. The current services are skeletons. This contract defines the agreed implementation baseline.

**V2.1** identifies an explicit architecture requirement. **Decision** identifies an implementation interpretation or wire convention. Endpoint paths are from v2.1 §3.3 unless identified as implementation choices. The DTOs map the §4 domain model to the wire. The restrictions in §3.5 and §6.3 govern access and transitions.

## Ownership and routing

| Owner | Authoritative data | Gateway paths |
| --- | --- | --- |
| Auth | Accounts, credentials, roles and refresh sessions in `auth_db` | `/auth`, `/users` |
| Report | Report content, citizen ownership, photos, categories and PostGIS coordinates in `report_db`. Workflow fields are read projections. | `/reports`, `/categories` |
| Workflow | Status, severity and priority decisions, review, assignments, departments, history and AI results in `workflow_db` | `/workflow`, `/departments`, `/priority-rules`, `/stats` |
| Notification | Recipient notifications, read state and channel preferences in `notification_db` | `/notifications` |

**V2.1** Browser routes start with `/api`. Gateway strips that prefix. Java services use Eureka. AI stays outside Eureka and has no database. MinIO stores private photos and embeddings. Broker events and authorized APIs carry cross-service data. Each service owns its migrations and credentials.

## REST contracts

Notation for role cells: C = `CITIZEN`, M = `MANAGER`, G = `AGENT`, A = `ADMIN`. Authenticated endpoints require the bearer access token except refresh/logout as described below. Resource checks apply in the owning service even when the Gateway accepts a role.

**Decision.** Use UUID strings for IDs, UTC RFC 3339 timestamps and ISO calendar dates for due dates. DTO fields marked `?` may be omitted when unavailable. Required fields are non-null. Use uppercase enum constants and publish allowed filter and sort fields in OpenAPI. List query parameters are `page,size,sort` (v2.1). Return `{items,page,size,totalItems,totalPages}` with a zero-based page, default size 20 and maximum 100. Add a unique ID tie-breaker to paged sorts.

### Auth

| Method and path | Authorization | Request → response |
| --- | --- | --- |
| `POST /auth/register` | Public, rate limited | `Register{email,password,firstName,lastName,phone?}` → 201 `User`. Public registration grants C. |
| `POST /auth/login` | Public, rate limited | `Credentials{email,password}` → 200 `Session{accessToken,tokenType,expiresIn}` and refresh cookie. |
| `POST /auth/refresh` | Valid refresh cookie, no access token required | No body → 200 `Session` and replacement cookie. |
| `POST /auth/logout` | Refresh cookie when present | No body → 204, revoke the presented session and expire cookie. Repeating logout is safe. |
| `POST /auth/password-reset/request` | Public, rate limited (IP + email) | `PasswordResetRequest{email}` → 202 generic confirmation regardless of account existence or enabled state. Issues single-use 30-min hashed token and emails trusted Portal/Dashboard link for enabled accounts only. |
| `POST /auth/password-reset/validate` | Public, rate limited | `PasswordResetValidate{token}` → 200 `{valid:true,loginTarget}` or 400 `INVALID_RESET_TOKEN`. |
| `POST /auth/password-reset/confirm` | Public, rate limited | `PasswordResetConfirm{token,newPassword}` → 200 `{loginTarget}`, consumes token atomically, updates BCrypt hash, revokes all active refresh sessions, and expires refresh cookie. |
| `GET /users/me` | Authenticated | → 200 `User` for token subject. |
| `PUT /users/me` | Authenticated | `ProfileUpdate{firstName,lastName,phone?}` → 200 `User`. Rejects unknown/protected properties (`roles`, `enabled`, `departmentId`, `email`). |
| `POST /users/me/password` | Authenticated, rate limited | `ChangePassword{currentPassword,newPassword}` → 204, verifies current password, revokes all active refresh sessions and pending reset tokens, and expires refresh cookie. |
| `GET /users`, `GET /users/{id}` | Live A | Staff directory restricted to single-role M/G accounts. List accepts page, size and optional role/enabled filters, ordered by email then ID → 200 page of `User`. Detail → 200 `User` or 404. |
| `PUT /users/{id}`, `DELETE /users/{id}` | Live A | `UserUpdate{firstName,lastName,phone?,enabled}` → 200 `User`. DELETE → 204. Changing enabled state requires the Workflow safeguard below. |
| `PUT /users/{id}/roles`, `PUT /users/{id}/department` | Live A | `RoleUpdate{roles[]}` carries exactly one M/G role. `DepartmentUpdate{departmentId}` uses a Workflow UUID. → 200 `User`. Changes require the Workflow safeguard below. |
| `POST /users/{id}/sessions/revoke` | Live A | No body → 204. Revoke all active staff refresh sessions. Repetition is safe. |
| `GET /users/invitations` | Live A | Page and size → 200 page of invitation metadata, newest issue first. |
| `POST /users/invitations` | Live A | `Invite{email,role}` with M/G → 201 `IssuedInvitation`. This implements the v2.1 administrator onboarding capability through private invitations. |
| `POST /users/invitations/{id}/reissue`, `DELETE /users/invitations/{id}` | Live A | Reissue an unaccepted invitation → 200 `IssuedInvitation` with a new token. Revoke an unaccepted invitation → 204. An accepted invitation returns 409 for both actions. |
| `POST /auth/invitations/accept` | Public, rate limited | `AcceptInvitation{token,password,firstName,lastName,phone?}` → 204 without minting access or refresh credentials. Auth creates a disabled staff account without a department. |

`User{id,email,firstName,lastName,phone?,enabled,roles[],departmentId?,createdAt?}`. Passwords, hashes, reset tokens and refresh secrets stay out of response DTOs and logs.

**Password reset & session security decision.** Reset tokens are 256-bit cryptographically random opaque values stored exclusively as SHA-256 hex digests in `password_reset_tokens` with a configurable expiration (default 30 minutes). Requesting a new reset revokes prior unused tokens for that user; confirmation consumes the token atomically (`UPDATE ... WHERE used_at IS NULL AND revoked_at IS NULL AND expires_at > now() RETURNING user_id`) to prevent concurrent reuse. Disabled accounts never receive reset emails and cannot redeem tokens. Reset links are built solely from validated server-configured origins (`AUTH_PORTAL_BASE_URL` for `CITIZEN`, `AUTH_DASHBOARD_BASE_URL` for `ADMIN`/`MANAGER`/`AGENT`), preventing open redirects. Both password reset and password change immediately revoke all refresh-token sessions in `auth_db`; previously issued stateless RS256 access JWTs retain their short maximum lifetime (15 minutes) until expiry — immediate access-token revocation is not implemented.

**Decision.** Staff administration checks the verified ADMIN claim and the current enabled ADMIN account in Auth. Effective role, department and enabled-state changes require a Workflow reservation, followed by an atomic Auth change and refresh-session revocation. Auth returns 409 `UNRESOLVED_ASSIGNMENTS` for an affected current ASSIGNED or IN_PROGRESS case, 409 `DEPARTMENT_INACTIVE` when an active destination or department is required, and 409 `ELIGIBILITY_CONFLICT` for competing mutations while an Auth eligibility operation is pending. Profile-only updates and explicit refresh revocation operate within Auth and respect the same pending-operation check. An unavailable Workflow safeguard returns 503 `WORKFLOW_SAFEGUARD_UNAVAILABLE` before Auth changes eligibility. Loss of an outcome acknowledgement after Auth commits leaves the reservation held for recovery. Existing access JWTs retain their usual maximum lifetime. Administrative routes still check live Auth authorization on every call.

`Invitation{id,email,role,issuedAt,expiresAt,state}` has state `PENDING`, `EXPIRED`, `REVOKED` or `ACCEPTED`. `IssuedInvitation{invitation,token}` carries the raw token only on creation or reissuance. Treat the token as a credential and deliver it through a trusted private channel. Send it in the acceptance request body. Auth stores a digest and applies a 24-hour expiry. Unknown, expired, revoked and spent tokens produce the same 400 `INVALID_INVITATION`. Use an allowed browser Origin when present. First-admin provisioning is a non-HTTP operator command.

### Report

| Method and path | Authorization | Request → response |
| --- | --- | --- |
| `POST /reports` | C | Multipart with JSON `report{description,latitude,longitude,categoryCode?}` and repeated `photos` parts → 201 `ReportDetail` with `SUBMITTED`. Owner comes from JWT. |
| `GET /reports/my` | C, own | Page/status query → 200 page of `ReportSummary`. |
| `GET /reports/{id}` | C own, M/A, G assigned | → 200 `ReportDetail`. |
| `GET /reports` | M/A, G limited to assignments | Page and category, status, severity, priority or date filters → 200 page of `ReportSummary`. |
| `GET /reports/map` | M/A, G limited to assignments | `west,south,east,north` viewport, optional `categoryCode,status,priority,departmentId,from,to` → 200 bounded collection of `MapPoint{reportId,latitude,longitude,status,categoryCode?,priority?}`. |
| `GET /reports/nearby` | Internal AI workload only. | `latitude,longitude,radiusMeters,from,to,excludeReportId?` → 200 limited `NearbyCandidate{reportId,distanceMeters,createdAt,embeddingRef?}[]`. |
| `GET /categories` | Authenticated. Citizens can read active categories. | → 200 active `Category{id,code,label,active}[]`. |
| `GET /categories/admin` | A, verified live | `page,size` → 200 page of `Category`, including inactive entries, ordered by code. |
| `POST /categories`, `PUT /categories/{id}` | A | `CategoryWrite{code,label,active}` → 201 or 200 `Category`. The update ID path resolves the §3.3 shorthand. |
| `POST /categories/import` | A, verified live | No request body → 200 `{created,existing}`. Adds missing entries in the approved starter catalog. |

Report checks the authenticated subject against Auth's live `GET /users/me` record for category administration. A disabled or demoted account receives 403 even with an otherwise valid admin token. If Auth cannot verify the account, Report returns 503. Codes are immutable. Duplicate creation and changes to a code return 409. Updating a label or active flag preserves the category ID, historical reports and Workflow rule keys. The import adds only missing codes. Report audits actual changes with the actor and prior values in the same transaction.

`ReportSummary{id,userId,description,categoryCode?,latitude,longitude,severity?,priority?,status,createdAt,updatedAt}`. `ReportDetail` adds `attachments[]{id,fileName,contentType,sizeBytes,downloadUrl,expiresAt}` and `statusHistory[]{oldStatus,newStatus,changedAt,publicComment?}` from the Workflow projection in Report. Citizen report responses omit staff identifiers, internal comments and analysis. Report builds public history from status transitions ordered by Workflow revision. Only the optional, explicitly public `ReportStatusChanged.data.publicComment` from the existing agent start/resolve status-note form is returned; the legacy `comment` field and review reasons are never projected. Portal reads use Report only. `nearby` remains off browser traffic even though the Gateway has a broad `/reports/**` matcher. Report must authorize the internal caller independently.

**Decision.** Citizens read their own reports. Managers and administrators read reports within authorized scope. Agents read assigned reports. Apply these checks consistently to detail, listings and map results. The broad Gateway matcher must deny external `/api/reports/nearby` explicitly. Report verifies the AI workload identity independently. Workflow events populate Report's assignment and citizen-visible status projections. Workflow also publishes a staff-authorized `GET /workflow/cases?reportId={id}` lookup that returns the case ID or 404, an implementation addition for staff navigation. A missing or stale assignment projection must not grant access. Store embedding references from accepted AI results through Workflow's authorized internal Report integration and keep direct database access service-local.

**Map decision.** Bounds are finite, non-wrapping WGS84 rectangles at most 30 degrees wide or high. `from` and `to` are inclusive UTC calendar dates for report creation. Report looks up indexed positions, then delegates one batch of at most 1,000 candidate IDs and an optional department filter to Workflow at `POST /internal/workflow/report-map-scope`. This route is unreachable through Gateway. Workflow validates the original staff bearer token and its live department and assignment scope, then returns the permitted IDs and current status, category and priority. The Gateway response contains at most 200 authorized points in newest-first order. A viewport larger than the allowed rectangle or candidate budget returns `MAP_VIEW_TOO_WIDE`. Unavailable Workflow authorization returns `503` without coordinates. Category falls back to the citizen's selection before Workflow sets a category. The map response carries neither identity, report descriptions, attachment links nor assignment details.

### Workflow

| Method and path | Authorization | Request → response |
| --- | --- | --- |
| `GET /workflow/pending-validation` | M/A | Page/filter → 200 page of `Case` with reviewable analysis. |
| `POST /workflow/cases/{id}/manual-review` | Scoped M/A | No body → 200 `Case`. Request evaluation of the system analysis timeout for an `UNDER_ANALYSIS` case. |
| `PUT /workflow/cases/{id}/validate` | M/A | `Validation{decision,categoryCode?,severity?,priority?,reason?}` → 200 `Case`. Require reason on rejection. |
| `POST /workflow/cases/{id}/assign` | M/A | `AssignmentInput{departmentId,agentId,dueDate?}` → 201 `Assignment`. |
| `GET /workflow/my-assignments` | G, own | Page/status → 200 page of `Assignment`. |
| `PUT /workflow/cases/{id}/status` | G assigned, M/A as §6.3 allows | `StatusChange{status,comment?}` → 200 `Case`. |
| `POST /workflow/cases/{id}/comments` | G assigned, authorized M/A | `CommentInput{message}` → 201 `Comment{id,message,authorId,createdAt}`. |
| `GET /workflow/cases/{id}/comments` | G currently assigned in own department, scoped M/A | `page` (default 0), `size` (default 20, max 100) → 200 page of internal `Comment` records ordered by `createdAt`, then ID, ascending. Workflow rechecks live staff scope per request. |
| `POST /workflow/duplicates/{id}/merge`, `POST /workflow/duplicates/{id}/dismiss` | M/A | `DuplicateDecision{reason?,canonicalReportId?}` → 200 `DuplicateResult{id,decision,canonicalReportId?}`. |
| `GET /departments`, `POST /departments` | A per §3.3. M may use GET to list active departments for assignments. | Page → 200 page of `Department`. `DepartmentWrite{name,description?,active}` → 201 `Department`. |
| `GET /departments/my` | Live G, M, A | → 200 `Department` for the caller's own assigned department (resolved via live Auth staff directory), or 204 when unassigned. |
| `PUT /departments/{id}` | Live A | `DepartmentWrite{name,description?,active}` → 200 `Department`. `active` is required on update. Deactivation returns 409 if it would strand work or affect an outstanding reservation. |
| `GET /departments/{id}/eligible-agents` | Live A, live M in own active department | Page and size → 200 page of `EligibleAgent{id,firstName,lastName}`, ordered by last name, first name and ID. Lists currently enabled agents with exact membership and excludes reserved staff. Assignment rechecks live eligibility. |
| `GET /priority-rules`, `PUT /priority-rules` | A | → 200 `PriorityRule[]`. Full replacement with `PriorityRule[]` → 200 saved rules. |
| `GET /stats/dashboard` | M/A | Date range and optional department → 200 `DashboardStats{totals,byStatus,byCategory,byDay}`. |

`Case{id,reportId,categoryCode?,severity?,priority?,status,analysis?,validatedBy?,validatedAt?}`. `Analysis{predictedCategory,predictedSeverity,similarReports[],modelVersion,analysisDate}`. `Assignment{id,caseId,reportId,departmentId,agentId,assignedBy,assignedAt,dueDate?}`. `Department{id,name,description?,active}`. `PriorityRule{categoryCode,severity,basePriority}` is keyed by category and severity. Use the matching configured rule or the v2.1 severity default. An authorized review may override priority with a recorded reason. Workflow uses case IDs in URLs and report IDs across services. V2.1 §6.3 governs status transitions, with 409 for illegal transitions and a manual validation path after AI failure or timeout.

**V2.1 transitions with implementation wire values.** `SUBMITTED → UNDER_ANALYSIS` on ReportCreated. `UNDER_ANALYSIS → AWAITING_VALIDATION` on AI completion, failure or timeout. Manager/admin can reject with reason, correct while awaiting validation, assign following validation, or reassign while assigned. The assigned agent starts and resolves work via `ASSIGNED → IN_PROGRESS → RESOLVED`. §3.5 shows broader staff status access than §6.3's actor column. Apply §6.3’s narrower transition actor rule. Preserve `LOW, MEDIUM, HIGH, CRITICAL` severity and base priority mapping `P4, P3, P2, P1` respectively.

**Issue #23 manual fallback implementation.** Workflow checks the elapsed time since the recorded `REPORT_CREATED` transition. The positive `WORKFLOW_ANALYSIS_TIMEOUT_SECONDS` setting defaults to 60. Before the deadline it returns 409 `ANALYSIS_TIMEOUT_NOT_ELAPSED`. An incompatible current state returns 409 `ILLEGAL_WORKFLOW_TRANSITION`. On success the system records `ANALYSIS_TIMED_OUT`, audits the requesting reviewer separately, and emits the existing `ReportStatusChanged` event. The request neither approves the case nor provides an AI suggestion. An AI outcome that wins the case lock before the fallback follows the normal path. An outcome arriving after manual fallback is acknowledged and deduplicated without being exposed as a suggestion.

### Notification and AI boundary

| Method and path | Authorization | Request → response |
| --- | --- | --- |
| `GET /notifications` | Authenticated recipient only | Page/read filter → 200 page of `Notification{id,reportId?,type,title,message,channel,read,createdAt}`. |
| `PUT /notifications/{id}/read` | Recipient only | No body → 204, repeatable. |
| `GET /notifications/stream` | Authenticated recipient only | 200 `text/event-stream`. Event `notification.created` with notification ID and `Notification` JSON. Fetch with bearer authentication and replay on reconnect as specified below. |
| `GET /notifications/preferences`, `PUT /notifications/preferences` | Authenticated recipient only | Read/replace `Preferences{inAppEnabled,emailEnabled}` → 200. |
| `POST /ai/cost-estimate` | M/A via Gateway | `CostEstimateInput{reportId}` → 200 `CostEstimate{currency,minimum?,maximum?,source?,available}`. Use an ISO 4217 currency code and decimal-string bounds in major units. Unavailable estimates omit bounds and source. |
| `POST /ai/classify`, `/ai/severity`, `/ai/embedding`, `/ai/similarity`; `GET /ai/models`, `/ai/health` | Internal only | ML requests use authorized object references and bounded candidate inputs. Responses return model version plus category confidence, severity confidence, embedding references or similarity scores as applicable. AI implementation supplies the operation schemas before integration. |

## Identity and service authorization

**V2.1** Auth issues 15-minute access JWTs and uses an HttpOnly refresh cookie. Gateway and resource services independently verify JWT and role policy. Use BCrypt and login throttling. Enforce resource ownership for citizens, assignment scope for agents and recipient scope for notifications. Protect production endpoints with HTTPS. Keep MinIO access private with expiring signed URLs.

**Decision.** Auth signs access tokens with RS256. Use `iss` for Auth's configured issuer, `aud` for the CivicSignal API audience, `sub` for the immutable user UUID, `iat`, `exp`, `jti` and `roles` from the v2.1 role enum. Set `exp` 15 minutes after issuance. Publish public keys through Auth's service-local `GET /.well-known/jwks.json`. Gateway and services use configured trust roots and an algorithm allowlist, validate signature, issuer, audience and time bounds, and select the key by `kid`. Keep retiring public keys available for at least the maximum token lifetime plus allowed clock skew. Ignore identity headers supplied by clients. Department and assignment authorization use authoritative business data. [JWT security guidance](https://www.rfc-editor.org/rfc/rfc8725.html)

**Decision.** Store only a hash of each server-generated opaque refresh token in Auth. Use an HttpOnly cookie with Secure in production, SameSite=Lax and path `/api/auth`. Serve production browser clients and Gateway same-site. Verify the approved Origin on browser login, refresh and logout. Rotate refresh tokens transactionally, revoke the session family when a previously used token is replayed, and expire sessions seven days after initial issue. Logout and account disabling revoke refresh sessions. Previously issued access tokens may remain valid until expiry. Do not refresh a disabled account. Use generic authentication errors. [Refresh token rotation guidance](https://www.rfc-editor.org/rfc/rfc9700.html)

**Decision.** For machine calls use short-lived signed workload credentials with an explicit target audience, service identity and least-privilege permissions such as `reports:nearby`. Validate them separately from user tokens. Preserve verified user context where resource authorization requires it. Use TLS and scope broker permissions to the workload's routing and queue operations. Limit MinIO permissions to required prefixes. Provisioning and key rotation are deployment dependencies.

**Decision.** Stream SSE using authenticated `fetch` with the bearer token in the Authorization header. Never put bearer or refresh tokens in URLs. On disconnect, reconnect with bounded exponential backoff and `Last-Event-ID`. On token expiry or 401, refresh once and reconnect with the replacement token. Enforce access-token expiry on open streams. Notification persists messages before sending, replays retained notifications only for the authenticated recipient and deduplicates overlap at the client by ID. For an invalid or expired cursor, reload the notification list and re-establish the stream.

## RabbitMQ integration

**V2.1 §3.4** Use the topic exchange `civicsignal.events`, consumer-specific queues, delayed retry and a DLQ. Each consumer records processed event IDs. Notifications consume domain events and produce in-app/SSE or email delivery. §3.4 defines no Notification-published broker event.

| Event / routing key | Producer → consumers | Business payload from v2.1 |
| --- | --- | --- |
| ReportCreated / `report.created` | Report → AI, Workflow | reportId, userId, imageKeys, latitude, longitude, description, createdAt |
| AIAnalysisCompleted / `ai.analysis.completed` | AI → Workflow, Notification | reportId, predictedCategory {code, confidence}, predictedSeverity {level, confidence}, imageEmbeddingReference, possibleDuplicate, similarReports [{reportId, imageSimilarity, textSimilarity, distanceMeters}], modelVersion |
| AIAnalysisFailed / `ai.analysis.failed` | AI → Workflow | reportId, reason, attempts |
| ReportValidated / `workflow.validated` | Workflow → Report, Notification | reportId, category, severity, priority, validatedBy |
| ReportAssigned / `workflow.assigned` | Workflow → Report, Notification | reportId, departmentId, agentId, dueDate |
| ReportStatusChanged / `workflow.status.changed` | Workflow → Report, Notification | reportId, oldStatus, newStatus, changedBy, comment |
| DuplicatesMerged / `workflow.duplicates.merged` | Workflow → Report, Notification | canonical report ID and merged report IDs |

**Decision.** Retain v2.1 routing keys and business fields under `data` in `{eventId,eventType,schemaVersion,occurredAt,producer,correlationId,causationId?,data}`. `eventId` is a UUID allocated once per logical event and reused on retries. `schemaVersion` starts at integer 1. `occurredAt` uses UTC. The envelope supersedes the flat v2.1 example as the wire representation. Preserve the example's business field names. Allow backwards-compatible optional additions within a version. Breaking changes require a new version and a consumer migration before producer cutover. Workflow adds monotonic per-report `workflowRevision` to projection events. Apply revisions to the relevant projection and do not regress it when messages arrive out of order. Carry business fields necessary to rebuild that projection or fetch an authorized authoritative snapshot.

**Decision.** Persist state changes and outgoing events together in a transactional outbox. Publish with broker confirmation and acknowledge inbound events after the idempotent effect is durable. Index processed IDs by consumer and event ID. Process at most **three total attempts**, the initial attempt plus at most two delayed retries. Send permanent errors and exhausted transient errors to the DLQ, preserving event IDs for controlled redrive. AI uses a deterministic MinIO result key per source event ID and model version, with conditional first-writer persistence and a stable result event ID. A retry republishes the persisted result. Workflow deduplicates the result event.

**Decision.** Workflow is authoritative for citizen-visible status. Notification derives citizen status notifications only from `ReportStatusChanged`. AI results and other assignment/validation events cannot independently emit the same citizen status alert. Other subscribed events may drive staff updates. Notification resolves the recipient ID through an authorized Report lookup and contact data through an authorized Auth lookup. Implement those lookups on the internal network with dedicated workload scopes and return only the fields required for delivery. Uniquely key deliveries by event, recipient and channel. Retry transient SMTP failures and track ambiguous acknowledgments for reconciliation. These choices preserve Workflow ownership and prevent duplicate application-level status notifications.

## Errors and validation

**V2.1** Use RFC 7807 Problem Details and per-service OpenAPI. Document auth, validation and state errors consistently. §6.3 requires 409 for a forbidden state transition. Validate photo count, size and MIME. The submission use case allows one to five photos.

**Decision.** Respond with `application/problem+json` and `{type,title,status,detail,instance,code,traceId,violations?}`. Use stable machine codes and `violations[]{field,code,message}` for invalid fields. Keep secrets, stack traces and internal exception types out of responses. Gateway errors use the same shape. Status conventions:

| Status | Meaning |
| --- | --- |
| 200 / 201 / 204 | Successful read/update, resource creation with Location, or successful empty operation |
| 400 | Invalid JSON, field, UUID, filter or coordinate |
| 401 / 403 | 401 for missing or invalid credentials. 403 for insufficient role or scope, except for the cross-citizen 404 rule below. |
| 404 | Missing resource or unauthorized cross-citizen resource access. Use the same response shape to avoid revealing existence. |
| 409 | Duplicate account, stale write or forbidden state transition |
| 413 / 415 | Payload larger than permitted, or unsupported media type |
| 429 | Rate limited, include Retry-After when available |
| 500 / 502 / 503 | Unexpected error, upstream failure, or temporary unavailability |

Validate nonblank report text, bounded WGS84 latitude/longitude, coordinate pair completeness and image decoding as well as MIME. Limit trimmed descriptions to 1,000 characters. Require one to five images, at most 5 MiB each, with JPEG, PNG or WebP content. Enforce a 26 MiB multipart request ceiling at Gateway and Report to allow bounded metadata and encoding overhead. Reject unsupported or mismatched image content. Validate active categories, assigned agent and department consistency, positive capped query radius and ordered time/bounds filters. Require confidence and similarity values in [0,1] and nonnegative distance. Publish the §4 and §6 enum values in OpenAPI. [Problem Details reference](https://www.rfc-editor.org/rfc/rfc9457.html)

## Integration order and approvals

1. Produce OpenAPI and event schema fixtures from this contract. Coordinate owner-by-owner database migrations.
2. Auth issues tokens. Gateway and services enforce role checks. Report then adds validated upload, MinIO, PostGIS and citizen tracking.
3. Validate versioned event schemas before publishing ReportCreated. Workflow may implement and test its state machine against fixtures while Report is in progress.
4. Connect Workflow projections, Notification deliveries and live browser adapters. Validate replay, isolation, signed media and SSE reconnects on the local stack.
5. Add asynchronous AI and duplicate review after report intake and candidate queries work. Follow v2.1 manual review on failure. Keep cost estimation optional.

### Review checklist for implementation PRs

- [ ] Confirm OpenAPI and event fixtures match the approved ownership, routes, claims and wire conventions.
- [ ] Test role checks, resource isolation, refresh rotation and revocation, upload limits and safe error responses.
- [ ] Verify the deployed workload credentials and signing-key rotation, outbox replay and retry/DLQ behavior, Workflow projections and SSE replay.
- [ ] Verify cross-service behavior against the local stack and record component-specific coverage and prerequisites.

## Decision rationale

| Decision | Rationale |
| --- | --- |
| Role and resource checks, private AI lookup, active citizen category reads | Enable citizen submission and staff operations while protecting reports and geospatial candidate data. |
| Short signed tokens, rotating refresh sessions and account disabling | Keep verification local, bound access-token exposure, revoke session renewal and preserve references and audit history. |
| Versioned envelopes, a three-attempt ceiling, outbox and deduplication | Preserve v2.1 business data and permit coordinated changes and safe redelivery without unbounded retry. |
| Workflow-owned citizen status and fetch-based SSE | Publish one source of status changes and keep bearer tokens out of URLs while supporting reconnects. |
| Image limits, 403 for role checks and cross-citizen 404 | Bound resource use and avoid disclosing the existence of another citizen’s report. |
