# Report Service persistence

Report owns `report_db`. The database owner in `REPORT_DB_USER` runs Flyway through the service's normal startup. The Compose bootstrap installs PostGIS in `public` with the PostgreSQL administrator. For a separately provisioned database, have the database administrator run `CREATE EXTENSION IF NOT EXISTS postgis WITH SCHEMA public;` in `report_db` before starting Report with its dedicated credentials. The service user needs to own the Report database or have permission to create and own its `report` schema. It does not need superuser privileges.

Flyway stores its migration history and application tables in the `report` schema. V1 enables or verifies PostGIS in `public`. V2 creates `categories`, `reports`, and `attachments`. Hibernate validates the entity schema. The category code is the stable primary key and the category UUID supports the approved API DTO. The migrations leave the category catalog empty for a future issue to populate.

Reports store bounded WGS84 longitude and latitude and generate the SRID 4326 `geography(Point,4326)` column. Separate GiST indexes support meter-based radius searches and inclusive, axis-aligned bounds. The nearby repository query uses a half-open UTC time window `[from, to)` and orders by distance and report ID. The bounds query accepts west, south, east, north in that order and uses a single non-wrapping rectangle. Both are internal persistence primitives. Future APIs must validate parameters and apply the approved identity and resource scope before limiting results.

Attachments store validated metadata and object keys. Status, severity and priority columns hold Report's view of Workflow data. Auth IDs are opaque UUID references. Category and attachment foreign keys stay in Report.

## Private photo storage

Photo storage is opt-in. The local MinIO API and console run on ports 9000 and 9001. Use the MinIO administrator to create the private `civicsignal-report-photos` bucket and attach the [Report policy](../../infrastructure/minio/report-photos-policy.json) to a dedicated MinIO user. The policy grants object read, write and delete under `reports/` in that bucket. It grants neither bucket administration nor anonymous access. Leave bucket versioning off for the staging bucket so compensation removes staged bytes.

After configuring an `mc` alias as the MinIO administrator and exporting dedicated Report credentials in a trusted terminal, provision the default bucket with these commands:

```sh
mc mb --ignore-existing local/civicsignal-report-photos
mc anonymous set none local/civicsignal-report-photos
mc admin policy create local report-photos infrastructure/minio/report-photos-policy.json
mc admin user add local "$REPORT_PHOTO_ACCESS_KEY" "$REPORT_PHOTO_SECRET_KEY"
mc admin policy attach local report-photos --user "$REPORT_PHOTO_ACCESS_KEY"
```

| Setting | Purpose |
| --- | --- |
| `REPORT_PHOTO_ENABLED` | Set to `true` after provisioning. Defaults to `false`. |
| `REPORT_PHOTO_ENDPOINT` | Defaults to `http://127.0.0.1:9000`. Use an HTTPS origin reachable by Report and link recipients outside local development. Preserve its host when proxying signed requests. |
| `REPORT_PHOTO_BUCKET` | Defaults to `civicsignal-report-photos`. Update the policy resource if the bucket changes. |
| `REPORT_PHOTO_ACCESS_KEY`, `REPORT_PHOTO_SECRET_KEY` | The dedicated Report principal. Keep credentials outside Git and avoid the MinIO root principal. |
| `REPORT_PHOTO_REGION` | Defaults to `us-east-1`. Match the bucket's region. |

`ReportPhotoStorage` accepts one to five JPEG, PNG or WebP images, each at most 5 MiB. It checks the declared type against decoded image data and limits each photo to one frame and 25 million pixels. Object names use the report UUID and a random UUID. Batch upload failures attempt to remove every attempted key, including the last key if MinIO accepted the write before the response failed.

Citizen retrieval issues a five-minute GET link after checking attachment and report ownership. Staff retrieval issues a one-minute GET link after Workflow confirms current access. Treat issued links as bearer credentials until they expire and omit them from logs.

## Citizen report API

Send a citizen access token in the `Authorization: Bearer <token>` header. The Gateway publishes the following routes. Direct calls to the local Report service use the same paths without `/api`.

| Method and path | Request and response |
| --- | --- |
| `POST /api/reports` | One `report` part with `Content-Type: application/json`, fields `description`, `latitude`, `longitude`, and optional `categoryCode`. Repeat the `photos` part once per image. Returns `201`, the report detail, and its `Location`. |
| `GET /api/reports/my` | Optional `status`, zero-based `page`, `size` from 1 to 100, and `sort` of `createdAt,asc`, `createdAt,desc`, `updatedAt,asc` or `updatedAt,desc`. Defaults to page 0, size 20 and newest creation first. Returns only the citizen's reports. |
| `GET /api/reports/{id}` | Returns persisted detail and fresh private photo links to the owning citizen or staff authorized by Workflow. Cross-citizen lookups return the same `404` as a missing report. Staff scope denial returns `403` and an unavailable authorization check returns `503`. |

```sh
curl -H "Authorization: Bearer $ACCESS_TOKEN" \
  -F 'report={"description":"Nid de poule","latitude":33.59,"longitude":-7.62};type=application/json' \
  -F 'photos=@road.jpg;type=image/jpeg' \
  http://localhost:8080/api/reports
```

The Gateway enforces the 26 MiB request limit, including chunked uploads. Report enforces the same limit and the 5 MiB file limit. The metadata may omit the category. A supplied category must be active. New reports start at `SUBMITTED`. Reads reflect the stored status, and `statusHistory` remains empty until Workflow supplies its citizen-visible projection.

### Staff report detail

Set `REPORT_WORKFLOW_URL` to the trusted direct Workflow origin. It defaults to `http://127.0.0.1:8083` for local development. Use HTTPS for a remote origin. Report forwards the verified staff bearer token to Workflow's existing case-by-report lookup on every staff detail request. Workflow checks live Auth role and department membership and its current assignment record. Admins have cross-department scope, managers follow Workflow's department and unassigned-case rules, and agents require their current assignment in their active department. Staff access requires a Workflow case.

## Category administration

Set `REPORT_AUTH_URL` to the trusted direct Auth origin. It defaults to `http://127.0.0.1:8081`. Remote origins require HTTPS. Report rechecks the caller's enabled state and administrator role with Auth before every administration request.

Use the Gateway with an administrator access token. `GET /api/categories/admin?page=0&size=20` includes inactive categories. Create with `POST /api/categories` and edit with `PUT /api/categories/{id}`. Both take `{code,label,active}`. Keep the original code on updates. Set `active` to false to retire a category from the active catalog without removing historical references.

Run `POST /api/categories/import` explicitly to add missing entries from the starter catalog. It returns the numbers created and already present. Startup runs the audit migration and leaves the catalog as configured.

| Code | French label |
| --- | --- |
| `POTHOLE` | Nid-de-poule |
| `WASTE` | Déchets et dépôts sauvages |
| `STREETLIGHT` | Éclairage public |

Reassignment or access revocation blocks further detail requests as soon as Workflow denies access. A MinIO link issued earlier stays usable until its one-minute expiry. Citizen detail keeps its own database ownership check and remains available during a Workflow outage.

### Reconciling staged objects

Report and attachment rows commit in one database transaction. A confirmed rollback attempts to discard every staged photo. If cleanup fails, or the database commit outcome is unknown, logs identify the affected report UUID without exposing URLs or credentials.

For reconciliation, first allow active requests and recovery to finish. List the affected `reports/<report-id>/` prefix with an authorized operator account and compare the keys against committed rows in `report.attachments` for that report. Retain every referenced key. Recheck uncertain or unreferenced keys after a grace period and remove only confirmed orphans. This procedure is manual until a later issue adds durable cleanup.

## Verification

Run `docker compose build minio` once from the repository root to prepare the pinned MinIO test image. Run `./mvnw -B -ntp verify` on Linux or macOS, or `.\mvnw.cmd -B -ntp verify` on Windows, from `backend/report-service`. The suites use disposable PostgreSQL/PostGIS and MinIO containers. They check Flyway, spatial queries, private uploads, scoped credentials, signed-link expiry, and the citizen APIs over HTTP. CI builds the same MinIO image and requires all three Report integration reports without skips.
