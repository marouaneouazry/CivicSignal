# Disposable projection rehearsal

Run this against stageable builds of the current branch. It never reads the root dotenv, runs Docker Compose, or connects to the development infrastructure. It creates randomly named Docker resources, generates synthetic credentials and signing keys, uses assigned loopback ports, and removes its owned containers and volumes at exit. The projector is enabled only in its disposable JVM. The browser verifies the run's random marker before sending writes. Logs, synthetic backups, and the before/after fingerprints stay under ignored `.verification/`.

Use the existing local development Python environment with [its pinned requirements](../local-dev/requirements.txt), Java 21, Node, Docker Desktop, an installed Chromium-family browser, and a local Node directory with `playwright-core`. Keep the pinned PostGIS and RabbitMQ images and the pinned local MinIO image available in Docker. Build MinIO from [the existing Dockerfile](../minio/Dockerfile) if it is missing. The rehearsal does not fetch replacement image tags.

Build both frontend applications and package backend JARs in a scratch directory so existing running installations and their JARs remain available. Run the commands from the repository root and supply the local Playwright package location.

```powershell
$build = Join-Path (Resolve-Path .verification).Path ('projection-build-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $build | Out-Null
git archive --output="$build/source.tar" HEAD backend infrastructure/minio
tar -xf "$build/source.tar" -C $build
foreach ($name in 'eureka-server','api-gateway','auth-service','report-service','workflow-service','notification-service') {
    Push-Location "$build/backend/$name"
    try {
        .\mvnw.cmd -B -ntp '-DskipTests' package
        if ($LASTEXITCODE) { throw "Packaging failed for $name" }
    } finally { Pop-Location }
}
Push-Location frontend
try {
    npm.cmd run build
    if ($LASTEXITCODE) { throw 'Angular build failed' }
} finally { Pop-Location }

& .local-dev/python/Scripts/python.exe infrastructure/rehearsal/projection.py `
    --backend-jars "$build/backend" `
    --browser 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe' `
    --playwright-dir .verification
```

The rehearsal runs the Angular portal and dashboard through the real Gateway and Java services. It submits a synthetic report, verifies a signed photo and unsigned denial, performs staff review and assignment, checks recipient-scoped dashboard SSE, resolves the report and confirms citizen tracking and privacy. The script then stops its application processes, captures application-table fingerprints and outbox IDs and body hashes, and reads quorum queue positions and exact body hashes. It captures PostgreSQL logical dumps and a stopped RabbitMQ node data directory. Restoration uses a new PostgreSQL container and new RabbitMQ volume at the same pinned version and node identity. The restored fingerprints must match exactly.

Use the [cutover handoff](../../docs/handoffs/chore-report-projection-cutover.md) for the approval-gated persistent procedure. The synthetic restore establishes the mechanics. The eventual maintenance window still requires validating the actual approved backup in isolation before changing live routing or enabling the consumer.

## Municipal administration rehearsal

Package six backend JARs with the API changes from PRs #56, #57 and #58 in the scratch layout above. Build the portal and dashboard from the administration frontend branch. Run from the repository root with the same Python, Docker images and browser prerequisites.

```powershell
& .local-dev/python/Scripts/python.exe infrastructure/rehearsal/administration.py `
    --backend-jars "$build/backend" `
    --browser 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe' `
    --playwright-dir .verification
```

This rehearsal provisions the first administrator through the production Auth bootstrap service in a non-web fixture. It drives the dashboard with a mobile browser and routes requests through the real Gateway and service databases. A loopback-only relay simulates a lost Workflow response while genuine Auth and Workflow services keep and recover the reservation. A fresh broker and private MinIO bucket belong only to this run. Report projection stays disabled. Generated signing keys are removed at exit, and application logs stay under ignored `.verification/`.
