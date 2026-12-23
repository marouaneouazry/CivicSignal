# Frontend refinement · 23 December 2026

Requested directly by Marouane, with Yazid (@yazidixon) as reviewer. Branch `feature/frontend-polish` starts at `8e7dccb` on develop after the squash merge of account work in #79. [Draft PR #80](https://github.com/marouaneouazry/CivicSignal/pull/80), review requested from @yazidixon.

## Findings and decisions

The earlier 44-image audit at d2ee101 measured 362 px landing and 335 px submission documents on a 320 px viewport. Field navigation alone took 198 px at 390 px. The case screen buried costs in long analysis and displayed untranslated units. Retain Inter, navy and teal. Use fine dividers, compact headings, a consistent spacing scale and visible focus. Keep one form and the existing privacy notice. Reset the consent checkbox after a successful submission so a new incident starts unchecked.

- Citizen navigation has four mobile destinations. Profile, security and logout stay in the existing account menu. The unread dot uses the recipient endpoint with read=false, refreshed on session change and inbox load. It is a snapshot. Staff retain their existing SSE stream.
- Camera and gallery share the current validation and preparation code. GPS is first in location selection. Confirmed coordinates remain authoritative. Public history precedes private photos. The landing uses a 189 KB WebP derivative of the existing 3 MB PNG.
- Staff can collapse navigation on phones. Narrow queues use labeled rows. Operational status and decision shortcuts precede evidence and analysis. Agent directions and the existing intervention controls precede photos. Candidate photos load on explicit inspection, still using authorized expiring links.
- Display category names, French cost units and decimal formatting. Show the indicative amount with its caveat and optional details. Keep classification confidence separate from uncalibrated severity. Preserve role gates and manual decisions. The list DTO lacks attachment URLs and street addresses, so photos remain on authorized detail and directions use coordinates.

## Scope and integration

Frontend-only. The existing v2.1 and API-CONTRACTS.md boundaries apply. Citizen `/notifications` uses the citizen guard, existing bearer interceptor, GET /api/notifications and PUT /api/notifications/{id}/read. No contract, migration, infrastructure or provider changes. Build shared before clients. If Angular development servers cache missing shared imports after rebuilding the library, trigger a client rebuild after the package is available.

Changed under `frontend/projects`:

- shared theme, public barrel and report-labels.ts
- portal index and styles, app shell/routes, portal-auth destination allowlist, citizen-inbox and notifications, home, public/casablanca.webp, submission, incident-location, my-reports and citizen-report-detail, portal report/session specs
- dashboard index and styles, app shell, overview, reports, report-table, reports-map component, styles and spec, notifications, report-detail template, presentation helpers and tests, report-location-map, report-photo-gallery and report-duplicates

## Verification

Local evidence stays in ignored `.verification/polish/`. Compare with `.verification/ui-audit-d2ee101/screenshots/`. Screenshots include private content and are excluded from Git. Baseline predates profile support.

- `npm run build` in frontend built shared, portal and dashboard. Angular reports the existing Leaflet CommonJS and library builder warnings.
- `npm test -- <project> --watch=false` exercises standalone Angular tests with HTTP doubles. Includes multipart, consent, map coordinates, duplicate decisions, role controls, assignment, authentication, unread state, camera and gallery formats, French units and costs.
- Edge via Playwright against the standard Angular servers and Gateway. Citizen test sign-in succeeded. Submission, center selection and confirmation, and tracking fit 320, 360, 390, 430, 768 and 1440 px. A simulated denied GPS response retained manual controls. Selected and removed a local image, visited inbox, history and profile and confirmed Escape restored account focus. Public sign-in, registration, forgotten password and reset entry rendered. The signed-out session probe returned HTTP 401. Browser verification avoided persistent submissions, read-state changes, password resets, external inference and municipal decisions.

### Browser evidence and CI

- Standard citizen measurements are in `measurements.json`. Before/after pairs include mobile-first-screen-320, mobile-submission-320 and mobile-tracking-390 in the audit and new screenshots directories. See also gps-denied, preview, profile and account-menu in the local polish folder. The initial protected navigation run revealed low contrast on the active action. The corrected 320 px capture is screenshots/nav-320.png.
- The existing audit harness served the new built clients with the previous d2ee101 service packages and Gateway against a disposable copy of the retained academic data. Existing private storage served the demo photographs. The demo broker stayed stopped. The database clone was removed and the retained demo containers returned to their stopped state. These checks cover presentation with real persisted examples, not current staff authentication on the standard stack.
- Compare audit captures 08, 10, 11, 12, 13 and 17 with their numbered counterparts under screenshots. The manager validation shortcut focused the correct section. The expanded comparison aligned both photographs. At 390 px the agent navigation measured 60 px instead of 198 px. All 41 captured page/section measurements fit the requested document width.
- Opening a map preview initially changed Leaflet bounds and cleared the selected cluster. A fixed desktop filter/preview column preserves map width. The separate map-regression captures use the local dashboard with intercepted HTTP fixtures. Verify cluster and report previews after the viewport has settled at 320, 390, 1280 and 1440 px.
- Initial commit f13ceb1 passed all ten hosted checks, including [Angular](https://github.com/marouaneouazry/CivicSignal/actions/runs/51424797194), [Java](https://github.com/marouaneouazry/CivicSignal/actions/runs/51424797025), [Python](https://github.com/marouaneouazry/CivicSignal/actions/runs/51424797050), [RabbitMQ](https://github.com/marouaneouazry/CivicSignal/actions/runs/51424797001) and GitGuardian. See [head checks](https://github.com/marouaneouazry/CivicSignal/pull/80/checks) for the follow-up map fix.

## Limitations

The staff test sign-in on the standard stack was unavailable. Native camera and permission prompts, real mobile keyboards, outdoor legibility, assistive technology, slow-network performance and live decision mutations require follow-up. Keep the shared icon font until a tested subset covers both applications. Verify active assignment and resolution on authorized test data before release.
