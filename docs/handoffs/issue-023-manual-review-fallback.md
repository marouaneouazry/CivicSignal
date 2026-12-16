# Issue 023 — Manual review after analysis timeout

- [Issue #23](https://github.com/marouaneouazry/CivicSignal/issues/23) covers the broader asynchronous AI integration.
- [PR #48 to develop](https://github.com/marouaneouazry/CivicSignal/pull/48), with Yazid's review requested.
- Shared implementation. Workflow and the municipal dashboard are Yazid's areas. [Coordination note](https://github.com/marouaneouazry/CivicSignal/issues/23#issuecomment-7778149138)
- Branch `feature/manual-review-fallback` from develop `6ec53a1`, December 16, 2026.

## Implementation and decisions

Architecture v2.1 §6.3 describes a system timeout transition from `UNDER_ANALYSIS` to `AWAITING_VALIDATION`. A scoped manager or administrator can now ask Workflow to evaluate that timeout. Workflow checks the recorded `REPORT_CREATED` transition time against the positive `WORKFLOW_ANALYSIS_TIMEOUT_SECONDS` setting, which defaults to 60 seconds. Before the deadline the request returns 409 with `ANALYSIS_TIMEOUT_NOT_ELAPSED`. An incompatible case status returns the existing transition conflict. The transition remains a system action in history and in the event payload. Flyway V4 records the requesting reviewer in a separate nullable column in the same audit row.

After the transition, the dashboard uses the existing active Report catalog and Workflow severity enum for manual validation. Priority calculation, approval, assignment and their audit/event logic use the existing paths. The fallback itself records no approval or AI suggestion.

## Affected files, contracts and migrations

- Gateway and Workflow require manager or administrator for the additive bodyless `POST /api/workflow/cases/{id}/manual-review`. Workflow additionally verifies active staff and case scope through its existing review policy. The response reuses the current `Case` DTO.
- Workflow V4 adds nullable `status_history.requested_by` in `workflow_db`. Existing migrations, RabbitMQ routing and event schemas, and public case DTO fields remain compatible.
- Dashboard report detail adds the French manual-review action and the early-timeout message. Existing validation displays active categories and the standard severity choices.
- The Java CI report guard now requires Workflow Review and Delivery integration suites to run without skips.

## Tests and CI

- Local Gateway `mvnw.cmd -B -ntp -o test` passed the HTTP authorization suite. Packaging in the active Windows checkout could not replace the running Gateway's jar. Hosted Maven runs packaging in an isolated checkout.
- Local `npm test -- dashboard --watch=false` passed six tests, and `npm run build` passed for the shared library and both apps. The new dashboard tests click through manual review and normal validation, exercise the early-timeout error, and confirm agents cannot initiate it.
- Local Workflow `mvnw.cmd -B -ntp -o test` passed all five tests with zero skips, including the HTTP audit, catalog and priority checks, a request-versus-AI race, and late-result replay against real PostgreSQL and disposable RabbitMQ. The broker test drives the consumer and dispatcher explicitly with the scheduled pump disabled and waits for RabbitMQ's startup completion before declaring topology.
- Actionlint, staged diff checks and the staged credential scan passed.
- The first local Workflow test run picked up the local broker settings before scheduler isolation. In that window the local Notification ledger recorded 25 dead-lettered attempts, the live Workflow outbox recorded zero publishes, and zero notification records were created. The Notification main and retry queues were empty when checked. Existing messages and test dead letters were left in place. The final local run explicitly disabled the background pump in every Workflow test application.
- Hosted checks for the implementation commit are linked from [PR #48](https://github.com/marouaneouazry/CivicSignal/pull/48/checks). [Java CI](https://github.com/marouaneouazry/CivicSignal/actions/runs/49850414708) includes the required Workflow report assertion.

## Security and privacy

Authorization is checked against live Auth data before Workflow locks the case. The lifecycle locks the row before applying either a timeout or a broker outcome. If the AI outcome wins, normal validation applies. If manual fallback wins, Workflow commits a processed event ID for subsequently valid AI outcomes and acknowledges them without exposing a suggestion or creating another revision or status event. The reviewer UUID is retained in Workflow audit only. Existing delivery attempt, confirmation, retry and dead-letter rules apply.

## Demo and remaining scope

Start this branch's Gateway, Workflow and dashboard with the existing infrastructure. Sign in with a scoped manager or administrator, make sure there is at least one active category in Report, and open an **En analyse** dossier after the deadline. Choose **Ouvrir la revue manuelle**, select the category and severity, select **Valider**, then assign an enabled agent as usual. [Windows startup guide](../LOCAL-DEVELOPMENT.md)

Issue #23 remains open. The automatic analysis consumer, authorized photo reads for AI, inference, result publication, automatic timeout scheduling and inference retry/DLQ integration still need implementation. The full browser flow against the local municipal stack is separate from the component, HTTP and broker tests.
