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

`ReportPhotoStorage` accepts one to five JPEG, PNG or WebP images, each at most 5 MiB. It checks the declared type against decoded image data and limits each photo to one frame and 25 million pixels. Object names use the report UUID and a random UUID. Issue #9 will connect the storage component to submission limits and the database transaction. If the transaction fails, the caller must discard the staged batch after rollback. Batch upload failures attempt to remove every attempted key, including the last key if MinIO accepted the write before the response failed. If MinIO is unavailable during cleanup, reconcile that report prefix against persisted attachment metadata before deleting staged objects.

The citizen retrieval method issues a five-minute GET link after checking the authenticated subject against both the attachment and its owning report. Treat signed links as bearer credentials until expiry and omit them from logs. Staff access requires the approved resource checks in a future endpoint.

## Verification

Run `docker compose build minio` once from the repository root to prepare the pinned MinIO test image. Run `./mvnw -B -ntp verify` on Linux or macOS, or `.\mvnw.cmd -B -ntp verify` on Windows, from `backend/report-service`. The suites use disposable PostgreSQL/PostGIS and MinIO containers. They check Flyway, spatial queries, private uploads, scoped credentials, signed-link expiry and rollback cleanup. CI builds the same MinIO image and requires both Surefire reports without skips.
