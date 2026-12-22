# Citizen portal incident location

- Task requested directly. Issue #13 is the report submission foundation, and Issue #22 remains separate.
- Branch `feature/citizen-map-improvements` from `origin/develop` at `904d6a5`. Reviewer Yazid (@yazidixon).
- Draft [PR #72](https://github.com/marouaneouazry/CivicSignal/pull/72) targets `develop` with Yazid's review requested. [Hosted checks](https://github.com/marouaneouazry/CivicSignal/pull/72/checks)

## Implementation and decisions

The report form follows architecture v2.1 CU-02 and EF04 and the [approved multipart API](../API-CONTRACTS.md). Citizens can use **Ma position**, submit a French place search, tap the map, drag the marker, or move the map with the keyboard and select its center. Geolocation requires a user action. If a point was already chosen, including while permission was pending, a successful device lookup offers a separate replacement action. Denial, timeout, unavailable GPS and provider failures leave the manual path available. After confirmation the map remains navigable and the incident point is locked until the citizen chooses to edit it. Selecting a new point clears its previous address.

**Trouver l’adresse** explicitly resolves the current point. The editable address is an aid in the current draft. It is never used to derive new coordinates or included in the report payload. Confirmation and submission remain available after geocoding failure.

## Affected files and contracts

- `frontend/projects/portal/src/app/incident-location.*` owns the map and its form controls. `location-geocoder.*` owns the replaceable Photon adapter. `submission.*` requires confirmed WGS84 coordinates and retains the existing catalog, JSON part, photos, and upload handling. Portal styles cover the marker and zoom targets.
- The two existing citizen browser rehearsals explicitly confirm the point before uploading. The new `frontend/tests/citizen-map.smoke.cjs` uses isolated browser request fixtures. The branch has no backend, AI, dashboard, shared API, migration, or event contract changes and does not overlap Issue #22.

## Provider and privacy

- The existing OpenStreetMap tile layer keeps visible attribution. Requests use normal browser caching and modest interactive tile loading. [OSM tile usage policy](https://operations.osmfoundation.org/policies/tiles/)
- For occasional academic use, search uses the Photon demo server. Explicit submissions are debounced by 400 ms, with one new provider request per second per portal instance, small in-memory result caching, no retries, cancellation, timeouts, and a cooldown after throttling. Casablanca is a location bias with no country filter. [Photon demo terms](https://github.com/komoot/photon#demo-server) · [API parameters](https://github.com/komoot/photon/blob/master/docs/api-v1.md)
- For regular traffic, override `PORTAL_GEOCODER` in the portal application providers with a deployment-owned Photon endpoint or set it to `null` to expose manual selection only. Set the endpoint base URL and allow the portal origin in its CORS settings. The public demo has no availability guarantee. A public Nominatim endpoint, a paid API, and API keys are outside this design.
- The search sends only the explicitly submitted terms and public Casablanca bias. Reverse sends only the selected coordinates, rounded to five decimals, after an explicit lookup action. Both requests omit credentials and bypass the Gateway interceptor. Search and lookup send no report description, user identity, photo, or session data. The tile service can infer the viewed area from tile indices.

## Verification

- `npm run build` passed for shared, portal and dashboard. Angular reported the existing Leaflet CommonJS warning and shared builder deprecation.
- Angular standalone tests passed for portal (28), dashboard (19), and shared (1). Portal coverage includes provider cancellation, caching and throttling, permission errors, late geolocation, click and drag, foreign search results, provider errors, reverse failure, required confirmation and exact multipart metadata.
- Separate lookup probes using public Casablanca locations returned HTTP 200 with CORS for both search and reverse. Automated browser and unit checks mock geolocation/geocoding and do not call the persistent stack.
- The production portal passed Edge at 1280, 390 and 320 px. The browser exercised keyboard selection and actual marker dragging on desktop, touch selection and geolocation on mobile, provider outages and an out-of-country selection, confirmation before upload, and correct multipart coordinates with no draft address. The tile outage was simulated deliberately. The existing backend-coupled rehearsals were updated for confirmation and were not rerun against the persistent installation.
- To reproduce the browser smoke, build the portal and run `node frontend/tests/citizen-map.smoke.cjs <playwright-package-directory> <chromium-executable>` from the repository root. The test intercepts its isolated origin, Gateway, tiles and geocoding. Hosted checks are recorded on the PR.
