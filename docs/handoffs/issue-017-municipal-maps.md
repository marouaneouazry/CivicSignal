# Issue 017 — Municipal report maps

- [Issue #17](https://github.com/marouaneouazry/CivicSignal/issues/17) · [Scope coordination](https://github.com/marouaneouazry/CivicSignal/issues/17#issuecomment-7994428077)
- Branch `feature/municipal-maps` from `85a1764`, including merged PR #74. Reviewer Yazid (@yazidixon).
- [Draft PR #75](https://github.com/marouaneouazry/CivicSignal/pull/75) targets `develop`. [Hosted checks](https://github.com/marouaneouazry/CivicSignal/pull/75/checks)

## Implementation and decisions

- The new **Carte des signalements** route appears for signed-in staff. The Leaflet viewport displays authorized reports with status colors and category icons, groups nearby markers by screen grid, and offers an individual preview for each report in a cluster. Filters apply on the server. The map works with keyboard controls, touch, French place search and a Casablanca reset. The map has dedicated loading, no-results, viewport-limit and provider-outage states.
- Report detail embeds the same interactive map using coordinates from the existing authorized detail call. Missing or invalid coordinates produce a fallback. The agent itinerary opens the external provider only on an explicit click and includes the destination coordinates only. [Google Maps URL format](https://developers.google.com/maps/documentation/urls/get-started)
- The report schema has no persisted address field. The preview can look one up on request, as an indicative label. The reused Photon adapter sends only search terms or the explicitly requested location and omits credentials. It is rate-limited and intended for occasional academic use. `MAP_GEOCODER` supports a deployment-owned Photon instance or disables lookups when set to `null`. The city map preserves visible OpenStreetMap attribution. [Photon demo terms](https://github.com/komoot/photon#demo-server) · [OpenStreetMap tile policy](https://operations.osmfoundation.org/policies/tiles/)

## Affected files, contracts and integration

- The [report API contract](../API-CONTRACTS.md) describes inclusive UTC date filters, 30-degree bounds and the candidate/response caps. Report uses the existing PostGIS bounds index and the persisted coordinates. Effective category is the Workflow category or immutable citizen selection. Status and priority come from the current Workflow case.
- `POST /internal/workflow/report-map-scope` delegates the user's bearer to the existing live principal and scoped assignment query. Managers see their own department and existing unassigned review scope. Agents see their current assignments in their active department. Only authorized rows leave Report. Explicit out-of-scope department requests are denied, and unavailable Workflow access returns 503 without coordinates. Gateway's existing rules already protect the public route and deny the internal route.
- Roll out Workflow before Report, then update the dashboard. No migrations, event changes, worker settings or persistent infrastructure changes. Dashboard analysis, duplicate review, AI modules and existing report history remain outside the change. Photon implementation moved to the shared library and keeps the portal's existing token alias.

## Verification

- Angular workspace production build passed. Dashboard (27), portal (28), and shared (1) unit tests passed. The Leaflet CommonJS and shared builder warnings remain.
- Disposable `ReportApiTest` (9) and `WorkflowReviewTest` (1) passed with zero skips. They cover real PostGIS bounds and date filtering, authorized ID projection, cross-department denial, revoked and reassigned agent access, and fail-closed behavior.
- Browser reproduction after the workspace build uses `node frontend/tests/municipal-maps.smoke.cjs <playwright-package-directory> <chromium-executable>` from the repository root. The script uses mock Gateway and geocoder responses, mocks a tile outage, and never reaches persistent infrastructure.
- Edge passed on desktop (1,280 px) and with touch enabled at 320 and 390 px. The desktop run exercised grouping, place search, explicit reverse lookup, all filters, marker previews and the detail map. The mobile agent run checked scoped controls, touch selection, responsive width and the destination-only itinerary link. An early browser run exposed ambiguous select labels, so the filters now reference their labels explicitly.
- A separate real disposable Gateway → Report → Workflow smoke passed with synthetic private reports, real PostGIS and existing workload keys. It checked the out-of-viewport exclusion, permission and filter behavior, bounded coordinates-only response, denial of the internal Gateway route, and immediate loss/gain of marker visibility after reassignment. It did not activate or modify the persistent installation.
