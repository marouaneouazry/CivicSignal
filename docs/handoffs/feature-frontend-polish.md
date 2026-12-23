# Frontend refinement · 23 December 2026

Requested directly by Marouane, with Yazid (@yazidixon) as reviewer. Branch `feature/frontend-polish` starts at `8e7dccb` on develop after the squash merge of account work in #79. [Compare with develop](https://github.com/marouaneouazry/CivicSignal/compare/develop...feature/frontend-polish).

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
- dashboard index and styles, app shell, overview, reports, report-table, reports-map styles, notifications, report-detail template, presentation helpers and tests, report-location-map, report-photo-gallery and report-duplicates

## Verification

Local evidence stays in ignored `.verification/polish/`. Compare with `.verification/ui-audit-d2ee101/screenshots/`. Screenshots include private content and are excluded from Git. Baseline predates profile support.

- `npm run build` in frontend built shared, portal and dashboard. Angular reports the existing Leaflet CommonJS and library builder warnings.
- `npm test -- <project> --watch=false` exercises standalone Angular tests with HTTP doubles. Includes multipart, consent, map coordinates, duplicate decisions, role controls, assignment, authentication, unread state, camera and gallery formats, French units and costs.
- Edge via Playwright against the standard Angular servers and Gateway. Citizen test sign-in succeeded. Submission, center selection and confirmation, and tracking fit 320, 360, 390, 430, 768 and 1440 px. A simulated denied GPS response retained manual controls. Selected and removed a local image, visited inbox, history and profile and confirmed Escape restored account focus. Public sign-in, registration, forgotten password and reset entry rendered. The signed-out session probe returned HTTP 401. Browser verification avoided persistent submissions, read-state changes, password resets, external inference and municipal decisions.

## Limitations

The staff test sign-in on the standard stack was unavailable. Native camera and permission prompts, real mobile keyboards, outdoor legibility, assistive technology, slow-network performance and live decision mutations require follow-up. Keep the shared icon font until a tested subset covers both applications. Verify active assignment and resolution on authorized test data before release.
