# Report Service persistence

Report owns `report_db`. The database owner in `REPORT_DB_USER` runs Flyway through the service's normal startup. The Compose bootstrap installs PostGIS in `public` with the PostgreSQL administrator. For a separately provisioned database, have the database administrator run `CREATE EXTENSION IF NOT EXISTS postgis WITH SCHEMA public;` in `report_db` before starting Report with its dedicated credentials. The service user needs to own the Report database or have permission to create and own its `report` schema. It does not need superuser privileges.

Flyway stores its migration history and application tables in the `report` schema. V1 enables or verifies PostGIS in `public`. V2 creates `categories`, `reports`, and `attachments`. Hibernate validates the entity schema. The category code is the stable primary key and the category UUID supports the approved API DTO. The migrations leave the category catalog empty for a future issue to populate.

Reports store bounded WGS84 longitude and latitude and generate the SRID 4326 `geography(Point,4326)` column. Separate GiST indexes support meter-based radius searches and inclusive, axis-aligned bounds. The nearby repository query uses a half-open UTC time window `[from, to)` and orders by distance and report ID. The bounds query accepts west, south, east, north in that order and uses a single non-wrapping rectangle. Both are internal persistence primitives. Future APIs must validate parameters and apply the approved identity and resource scope before limiting results.

Attachments store validated metadata and object keys. Future submission validates image content and the one-to-five image rule, which spans multiple rows. Status, severity and priority columns hold Report's view of Workflow data. Auth IDs are opaque UUID references. Category and attachment foreign keys stay in Report.

## Verification

Run `./mvnw -B -ntp verify` on Linux or macOS, or `.\mvnw.cmd -B -ntp verify` on Windows. The Report integration test starts disposable PostgreSQL/PostGIS through Docker, runs Report with a non-superuser database owner, and checks Flyway, Hibernate, restart, constraints, spatial queries, and query plans. CI requires its Surefire result without skips.
