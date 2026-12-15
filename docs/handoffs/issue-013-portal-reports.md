# Issue 013 — Live citizen report submission and tracking

- Issue [#13](https://github.com/marouaneouazry/CivicSignal/issues/13).
- PR [#45](https://github.com/marouaneouazry/CivicSignal/pull/45) is open against `develop` with Yazid's review requested.
- Responsible developer Marouane. Reviewer Yazid (@yazidixon).
- Branch `feature/portal-reports` from `6f9ff33dab5c7f9e09eef13c9ce89fbff5a6c3a9`. PR #44 and the Report and storage dependencies are merged into develop.

## Implementation and decisions

The portal follows v2.1 EF02–04, EF12 and CU-02–03 and the [approved API contract](../API-CONTRACTS.md). The French report form reads the active category catalog, sends multipart metadata and repeated photos through the Gateway, and distinguishes upload progress from server confirmation. Validation or connectivity errors leave the draft available while the form remains open. A successful response shows the persisted report reference and a link to its detail.

Original JPEG, PNG and WebP photos within 5 MiB and the Report decoder's 25 MP ceiling are retained byte-for-byte. Larger images are decoded and resized proportionally, starting at a maximum long side of 3,200 pixels and JPEG or WebP quality 0.90. Bounded quality and size reductions stop at a long-side target of 1,800 pixels when resizing a larger image. Browser PNG fallback retains transparency. The portal rejects files it cannot encode within policy, and it does not crop. These choices retain visual detail for future analysis, which remains unevaluated. Back-end upload limits remain 1–5 images and 5 MiB each.

The citizen list fetches server-paginated, status-filtered data and cancels superseded queries. Detail reads current persisted fields, shows server-provided history, and renders private photo links returned by Report. The detail page can renew expired links with a fresh authorized read. Reloads fetch committed reports from the server.

## Affected files, contracts and migrations

Portal form, photo preparation, Gateway client, list and detail pages, route guard destinations, styles, Angular tests and root setup documentation. Angular XHR provides real upload progress, with the existing citizen bearer interceptor. No service, schema, MinIO policy or public contract migration.

## Tests and CI

- Local Angular build, 16 portal unit tests, three dashboard tests, and one shared-library test passed. Coverage includes exact multipart shape, progress and server confirmation, validation, network errors, preview removal, compression policy, filtered pagination, empty states, private photo renewal and identity regressions.
- The [mobile browser smoke script](../../frontend/tests/portal-reports.smoke.cjs) passed in Edge at a 390-pixel viewport against the production build and real Auth, Gateway, Report, disposable PostgreSQL/PostGIS, and the repository's pinned MinIO image. It generated a 4,200 × 3,000 test JPEG over 5 MiB, verified compression and photo removal, then exercised multipart persistence, signed retrieval, unsigned denial, reload, status filtering, network retry and expired-cookie redirection.
- All ten hosted checks passed on implementation commit `3eb2e22`, including the [Angular build and portal tests](https://github.com/marouaneouazry/CivicSignal/actions/runs/49662985772/job/152966371490). See the [PR checks](https://github.com/marouaneouazry/CivicSignal/pull/45/checks) for the current head.

## Security and privacy

The existing citizen session and protected routes govern report requests. Backend ownership comes from the verified JWT. Photo uploads omit client identity fields. Object previews are revoked on removal, success or teardown. Signed links are rendered only from authorized detail and are neither persisted nor attached to requests as bearer headers.

## Blockers and integration

Run Report with its private MinIO bucket configured alongside the existing Auth/Gateway services. Category selection is optional when the active catalog is empty or unavailable. The app displays status and history returned by Report. Workflow projections, live notifications and AI model integration follow their own work. The browser keeps draft data in the current form only. A lost response can follow a successful server commit, so the upload error directs the citizen to check My Reports before retrying.
