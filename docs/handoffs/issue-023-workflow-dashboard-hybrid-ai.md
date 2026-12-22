# Issue 023 / Hybrid AI (Part 3) — RabbitMQ Schema Evolution, Workflow/Notification Nullable Severity, and Dashboard Hybrid AI View

- Issue URL (or reason none): https://github.com/marouaneouazry/CivicSignal/issues/23 (coordinated with Yazid on https://github.com/marouaneouazry/CivicSignal/issues/23#issuecomment-7958327870)
- PR URL (branch/compare until opened; update afterward): https://github.com/marouaneouazry/CivicSignal/compare/develop...feature/workflow-dashboard-hybrid-ai
- Responsible developer / reviewer: Marouane (`@marouaneouazry`) / Yazid (`@yazidixon`, RabbitMQ, Workflow, Notification, Dashboard owner & required reviewer)
- Branch and base develop SHA: `feature/workflow-dashboard-hybrid-ai` from `origin/develop` (`a62b928`)
- Status and date (verify live): Ready for Yazid's review — 2026-12-22

## Implementation and decisions

Completes the end-to-end citizen -> AI -> Workflow -> Municipal Dashboard hybrid AI workflow with strictly backwards-compatible contract evolution:

1. **RabbitMQ v1 Schema (`infrastructure/rabbitmq/schemas/v1/event.schema.json`, `test_contracts.py`):**
   - Allows `AIAnalysisCompleted.data.predictedSeverity` to be `null` (when severity is unavailable/disabled, so AI never fabricates severity) OR `{level, confidence?: [0,1] | null}` (supporting both future calibrated Issue #21 predictions and temporary uncalibrated Gemini proposals without breaking existing fixtures).
   - Allows `AIAnalysisCompleted.data.imageEmbeddingReference` to be `null` while duplicate detection Issue #22 remains separate.
   - Documents optional `ReportCreated.data.citizenCategoryCode`.
2. **Workflow & Notification Services (`WorkflowEvent.java`, `WorkflowDtos.java`, `WorkflowReviewService.java`, `NotificationEvent.java`):**
   - Accepts nullable `predictedSeverity` (and uncalibrated `confidence: null`) and nullable `imageEmbeddingReference` on `AIAnalysisCompleted`.
   - Surfaces additive hybrid AI fields from `workflow.analysis_inbox` on `WorkflowDtos.Analysis` (`citizenCategoryCode`, `categoryDisagreement`, `severityAssessment`, `costEstimate`, `requiresManualReview`, `manualReviewReasons`).
   - Prevents model-only `OTHER` or `null` severity from bypassing manual validation; preserves all existing priority rules (`PriorityPolicy`), human approval, and late-AI-outcome deduplication after manual review.
3. **Municipal Dashboard (`frontend/projects/dashboard/`):**
   - Displays citizen-selected category, staff-validated category, EfficientNet predicted category + calibrated confidence, category disagreement alert, Gemini severity proposal + observable damage + justification + recommended intervention + missing/uncertain items (or explicit manual-selection fallback when null), indicative MAD repair cost + itemized breakdown + synthetic/non-approved-budget disclaimer, and existing French manual validation controls with `i18n` attributes for future Arabic/Darija localization.

## Affected files, contracts and migrations

- `infrastructure/rabbitmq/schemas/v1/event.schema.json`, `infrastructure/rabbitmq/test_contracts.py`
- `backend/workflow-service/src/main/java/ma/civicsignal/workflowservice/messaging/WorkflowEvent.java`
- `backend/workflow-service/src/main/java/ma/civicsignal/workflowservice/dto/WorkflowDtos.java`
- `backend/workflow-service/src/main/java/ma/civicsignal/workflowservice/service/WorkflowReviewService.java`
- `backend/workflow-service/src/test/java/ma/civicsignal/workflowservice/messaging/WorkflowHybridEventTest.java`
- `backend/notification-service/src/main/java/ma/civicsignal/notificationservice/messaging/NotificationEvent.java`
- `backend/notification-service/src/test/java/ma/civicsignal/notificationservice/messaging/NotificationHybridEventTest.java`
- `frontend/projects/dashboard/src/app/{dashboard-api.ts,report-detail-text.ts,report-detail.ts,report-detail.html,report-detail.spec.ts}`
- `docs/handoffs/issue-023-workflow-dashboard-hybrid-ai.md`
- **Database migrations:** None required (`workflow.analysis_inbox` already persists the full JSON event envelope).

## Tests and CI

- Local RabbitMQ schema contract tests: `python -m unittest discover -s infrastructure/rabbitmq -p test_contracts.py -v`
- Local Maven standalone tests: `WorkflowHybridEventTest` (2/2), `WorkflowStateMachineTest`, `NotificationHybridEventTest` (1/1).
- Local Angular dashboard unit tests & production build (`npm test -- dashboard --watch=false`, `npm run build`).
- Full disposable-broker RabbitMQ, PostgreSQL Workflow/Notification, and Angular CI suites run on GitHub Actions upon PR creation.

## Security and privacy

- Zero secrets, credentials, model weights, or private photos committed.
- Persistent RabbitMQ queues are never consumed, purged, or replayed.
- Dashboard escapes all Gemini/citizen text through Angular interpolation (zero `innerHTML`), marks estimates as non-approved budgets, and enforces manual staff validation.

## Blockers and integration

- Requires Yazid's review on shared RabbitMQ schema, Workflow, Notification, and Dashboard changes before merging.
- Companion PRs: PR #68 (AI service) and PR #69 (Report citizen-category preservation).
