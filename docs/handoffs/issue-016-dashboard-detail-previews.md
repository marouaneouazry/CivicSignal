# Issue 016 — Dashboard photo previews and comment history

- [Issue #16](https://github.com/marouaneouazry/CivicSignal/issues/16), scoped to the December 17 supervisor demonstration.
- [Draft PR #50 to develop](https://github.com/marouaneouazry/CivicSignal/pull/50), with Yazid's review requested.
- Branch `feature/dashboard-report-detail` from develop `753725b`. [Coordination note for Yazid](https://github.com/marouaneouazry/CivicSignal/issues/16#issuecomment-7784504201).

## Implementation

The report detail gallery renders the existing signed Report URLs with a no-referrer policy. Thumbnails show loading, unavailable and expired states. A native, keyboard-dismissible dialog enlarges the image. The gallery retires an expired URL and renews through an authenticated Report detail request, which rechecks live Workflow access. An authorization or retrieval failure removes the gallery's old photo data. MinIO's existing private storage, signing lifetimes and response headers are still used.

The dashboard reads municipal comments in chronological pages and refreshes the history after a successful submission. The signed-in user's name comes from the existing identity response. Other authors display the ID available on the authorized comment record. Workflow's current staff directory does not provide names for other users. Comments and file names render as text. The municipal draft and the optional citizen-visible status note are separate form fields and API requests. New French copy is grouped in `report-detail-text.ts` and comment bodies use automatic writing direction for mixed-language content.

## Shared API, database and integration

- Gateway adds scoped staff access to `GET /api/workflow/cases/{id}/comments?page=0&size=20` and forwards it to Workflow. The existing `Page<Comment>` shape contains `id`, `message`, `authorId` and `createdAt`. Sort order is oldest first with ID as the stable tie-breaker. Workflow checks enabled staff, department and current assignment scope in the request's read snapshot and returns `Cache-Control: no-store`.
- Workflow V5 adds an index on `comments(case_id, created_at, id)`. Posting comments keeps its existing API. There are no new events or Report contract fields.
- Run this branch's Gateway, Workflow and dashboard together for the demo. The existing authorized staff Report detail integration supplies the signed photo URLs. Open a dossier with photos, enlarge a thumbnail, and add an internal comment to see the history update.
- Yazid retains ownership of Report event projection and citizen-side synchronization. This branch has no projection changes or dependency on the persistent RabbitMQ backlog.

## Tests and CI

- `npm test -- dashboard --watch=false` passed all 12 tests, and `npm run build` passed. Tests cover rendering, expiry before and during display, renewal, modal controls, text-safe comments, history refresh and separate status-note submission.
- Gateway and Workflow `mvnw.cmd -B -ntp -o verify` passed. Workflow ran eight tests with zero skips and used disposable PostgreSQL and RabbitMQ. The comment assertions cover empty history, pagination, authored records, no-store, revoked and reassigned agents, cross-department managers and citizen denial. The targeted Report staff photo test passed with disposable PostGIS and MinIO.
- A mobile-width Edge smoke against two disposable HTTP fixture servers verified that the attachment response renders inline in the gallery, the dialog opens and dismisses with Escape, expired URLs are withheld until renewed, and posted comments appear as text without expanding the layout. This smoke used mocked API responses.
- A read-only comparison verified all 59 persistent RabbitMQ payload hashes and positions match the isolation incident inventory, with zero consumers and zero unacknowledged deliveries across all 16 queues.
- The first [hosted Java run](https://github.com/marouaneouazry/CivicSignal/actions/runs/49898204074) stopped the Report job at Docker Buildx setup, before the MinIO build and Maven tests. The targeted local Report integration test passed. See [PR #50 checks](https://github.com/marouaneouazry/CivicSignal/pull/50/checks) for the current head.
- Merged `origin/develop` at `a982427` after [PR #51](https://github.com/marouaneouazry/CivicSignal/pull/51) integrated Docker registry hardening. The merge had no conflicts and preserved the dashboard and backend files. The local dashboard suite passed 12 tests, the registry preflight suite passed six tests, and Actionlint and Git diff checks passed. See the [hosted checks on PR #50](https://github.com/marouaneouazry/CivicSignal/pull/50/checks) for the merge commit results.
