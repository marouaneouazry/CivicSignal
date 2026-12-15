# Issue 008 — Private MinIO photo storage

- Issue [#8](https://github.com/marouaneouazry/CivicSignal/issues/8).
- PR [#36](https://github.com/marouaneouazry/CivicSignal/pull/36) is open against `develop` with Yazid's review requested.
- Responsible developer Marouane (@marouaneouazry). Reviewer Yazid (@yazidixon).
- Branch `feature/minio-photos` from develop `17587785f844c1dff0f54eef49a6d9e9af25c783`.
- December 15, 2026. Report schema PR #35 and RabbitMQ contracts PR #34 are merged into the branch base. Approved API contracts from PR #28 are available.

## Implementation and decisions

Report validates a full batch of one to five JPEG, PNG or WebP photos before any upload. Validation bounds both the encoded bytes to 5 MiB and decoded single-frame data to 25 million pixels per photo. The service sends the detected, validated media type, applies private/no-store download headers, and stores each object in the private Report bucket under a generated key scoped to its report UUID. Bucket access uses a separate MinIO principal with a policy restricted to the Report photo prefix.

The citizen link method derives the owner UUID from authenticated JWT context and queries persisted metadata scoped to the attachment, report and owner. It rejects mismatches as not found and signs a GET for five minutes. No routes or staff authorization paths are introduced. This follows architecture v2.1 EF03, CU-02 and §3.5 and the [approved contracts](../API-CONTRACTS.md).

## Affected files, contracts and migrations

- `backend/report-service` storage configuration, validator, storage adapter, safe exception type, scoped attachment repository query, dependencies, docs and tests.
- `.env.example` adds opt-in storage configuration. `infrastructure/minio/report-photos-policy.json` defines the restricted bucket policy.
- `.github/workflows/java.yml` builds the existing pinned MinIO image and requires the storage and PostGIS Surefire reports. Authorization configuration, Flyway SQL, spatial indexes and RabbitMQ contracts stay in their owning changes.

## Tests and CI

- Windows `mvnw.cmd -B -ntp -o clean verify` with the local Maven cache passed. The real MinIO suite ran four tests and the real PostGIS suite ran one with no skips. MinIO ran from the repository's pinned build with disposable credentials and a restricted application user. Verified real JPEG/PNG/WebP uploads, anonymous and out-of-prefix denial, MIME/content and size rejection, authenticated ownership checks, server-enforced link expiry, idempotent deletion and cleanup after a simulated lost response following a successful upload. PostgreSQL verified the attachment lookup stays scoped to both owner and report.
- Actionlint passed. The workflow's report guard accepted the local Report and Auth suites and rejected synthetic missing and skipped MinIO reports.
- All ten hosted checks passed on implementation commit `76e9340`. The [Report job](https://github.com/marouaneouazry/CivicSignal/actions/runs/49599219696/job/152737560236) built the pinned image, ran all five integration tests, and verified both reports with zero skips. [Java](https://github.com/marouaneouazry/CivicSignal/actions/runs/49599219696), [Angular](https://github.com/marouaneouazry/CivicSignal/actions/runs/49599219807), [FastAPI](https://github.com/marouaneouazry/CivicSignal/actions/runs/49599219605), [RabbitMQ](https://github.com/marouaneouazry/CivicSignal/actions/runs/49599219556), and GitGuardian passed. See the [PR checks](https://github.com/marouaneouazry/CivicSignal/pull/36/checks) for the current head.

## Security and privacy

The [Report setup guide](../../backend/report-service/README.md) describes private bucket provisioning and HTTPS. Keys contain generated UUIDs and no submitted filenames. Credentials and signed URLs stay out of errors and logs. Storage uploads are enabled only after configuring the dedicated account; no persistent development bucket or volume was modified during testing.

## Blockers and integration

Issue #9 must call the batch and compensation methods around its own database transaction, enforce the approved multipart ceiling at the Gateway and HTTP layer, and use the authorized metadata when returning download links. A storage outage during cleanup may leave unreferenced objects for targeted reconciliation. Staff access requires the future report and assignment scope checks. Event delivery is owned by #11 and is separate from this change.
