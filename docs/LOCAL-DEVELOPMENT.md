# Windows local development

Marouane and Yazid each run their own local CivicSignal stack using the standard `civicsignal` Docker Compose project, root `.env` configuration, and fixed localhost ports. The tracked scripts under `infrastructure/local-dev/` are the single supported startup mechanism (any earlier standalone academic demonstration scripts are retired from normal workflow).

## Prerequisites

- Windows with an NTFS checkout, PowerShell 7.4 or newer (`pwsh`), and Git.
- Docker Desktop running Linux containers through WSL2, a local Windows named-pipe context, and Compose 2.24 or newer.
- Java 21 JDK on PATH (`java` and `javac`). If `JAVA_HOME` is set, it must point to the same Java 21 JDK. Maven is provided by the service wrappers (`mvnw.cmd`).
- Node.js 26 with npm 11 (CI uses Node 26.13.1 and npm 11.20.0).
- Python 3.12 on PATH (used for both provisioning and the `ai-service/.venv` runtime environment).
- The verified EfficientNet-B0 ONNX classification model bundle stored outside Git (for example `D:\CivicSignal\models\classification\v1`).
- Internet access on first run for Docker images / MinIO build, Maven dependencies, npm packages, Python packages, OpenStreetMap tiles, and optional Gemini API calls.

Run commands in PowerShell 7 from the repository root (`D:\Dev\CivicSignal`). Use `develop` as the integration baseline and branch every task from `origin/develop`.

## Standard ports

| Component | Port / URL | Managed by |
| --- | --- | --- |
| Citizen Portal (Angular) | `http://localhost:4200` | `Start.ps1` |
| Municipal Dashboard (Angular) | `http://localhost:4201` | `Start.ps1` |
| API Gateway | `http://localhost:8080/api` | `Start.ps1` |
| Auth Service | `http://127.0.0.1:8081` | `Start.ps1` |
| Report Service | `http://127.0.0.1:8082` | `Start.ps1` |
| Workflow Service | `http://127.0.0.1:8083` | `Start.ps1` |
| Notification Service | `http://127.0.0.1:8084` | `Start.ps1` |
| Eureka Server | `http://localhost:8761` | `Start.ps1` |
| Python FastAPI AI Service | `http://localhost:8002` | `Start.ps1` |
| Python Async AI Worker | Background process (no port) | `Start.ps1` |
| PostgreSQL / PostGIS | `127.0.0.1:5432` | Docker Compose |
| RabbitMQ AMQP / Management | `127.0.0.1:5672` / `http://localhost:15672` | Docker Compose |
| MinIO S3 / Console | `127.0.0.1:9000` / `http://localhost:9001` | Docker Compose |
| Mailpit SMTP / Web UI | `127.0.0.1:1025` / `http://localhost:8025` | Docker Compose |

Open the Angular UIs on **`localhost`** (`http://localhost:4200`, `http://localhost:4201`) so the standard loopback API Gateway origins match.

## Onboarding a new developer machine

1. **Clone the repository and checkout `develop`:**
   ```powershell
   git clone https://github.com/marouaneouazry/CivicSignal.git
   cd CivicSignal
   git checkout develop
   ```
2. **Obtain the external EfficientNet-B0 ONNX model bundle (kept outside Git):**
   - Download the verified `classification/v1` artifact bundle (`model.onnx`, `class_mapping.json`, `preprocessing.json`, `model_metadata.json`, `artifact_checksums.sha256`, `model_card.md`) from the team's shared Google Drive folder (`/CivicSignal/models/classification/v1`).
   - Extract it to a local folder outside the repository, e.g. `D:\CivicSignal\models\classification\v1`.
   - Verify the `model.onnx` SHA-256 matches `artifact_checksums.sha256` (`AI_VERIFY_CHECKSUMS=true` also verifies all artifacts automatically on startup).
3. **Run initial setup (creates ignored root `.env` on a fresh machine, provisions Docker, keys, Python venvs, and Angular deps):**
   ```powershell
   pwsh -NoProfile -File .\infrastructure\local-dev\Setup.ps1
   ```
4. **Configure root `.env` once:**
   - Open the ignored root `.env` file (`D:\Dev\CivicSignal\.env`) in your editor.
   - Set `AI_MODEL_DIR=D:/CivicSignal/models/classification/v1` and `AI_FAIL_FAST_ON_MISSING_MODEL=true`.
   - To enable optional Gemini severity assessment and dual-approved duplicate comparison in local academic testing, set:
     ```dotenv
     GEMINI_ENABLED=true
     GEMINI_API_KEY=<paste-your-key-here-once>
     GEMINI_MODEL=gemini-3.5-flash-lite
     GEMINI_TIMEOUT_SECONDS=20
     GEMINI_MAX_RETRIES=2
     AI_WORKER_ALLOW_EXTERNAL_GEMINI=true
     # Optional: use ACADEMIC_AUTO exclusively for controlled local academic testing with non-sensitive data
     # (safe default is MANUAL_APPROVAL, which requires explicit 3-checkbox manager review per report).
     AI_EXTERNAL_PROCESSING_MODE=MANUAL_APPROVAL
     DUPLICATE_DETECTION_ENABLED=true
     DUPLICATE_GEMINI_ENABLED=true
     DUPLICATE_RADIUS_METERS=100
     DUPLICATE_TIME_WINDOW_DAYS=30
     DUPLICATE_MAX_CANDIDATES=3
     ```
   - Keep `.env` ignored by Git and never commit or paste its values in logs, issues, or PRs. `Start.ps1` restricts `.env` ACLs to the current Windows user and passes `GEMINI_API_KEY` **only** to the server-side `ai-service` and `ai-worker` processes (never to Java services or Angular).
   - If `GEMINI_ENABLED=true` while `GEMINI_API_KEY` is blank, `Start.ps1` logs a safe warning and continues with local EfficientNet classification and manual municipal review.
5. **Start the complete application with one command:**
   ```powershell
   pwsh -NoProfile -File .\infrastructure\local-dev\Start.ps1
   ```
   On a fresh database, provision the first municipal administrator account with the interactive Auth CLI ([backend/auth-service/README.md](../backend/auth-service/README.md#provision-the-first-administrator)), then create departments, import starter categories, and invite staff in the municipal dashboard.

## Daily commands

```powershell
# Start infrastructure + 6 Java services + FastAPI AI + AI worker + Portal + Dashboard
pwsh -NoProfile -File .\infrastructure\local-dev\Start.ps1

# Check health of Docker, Java services, Eureka, AI FastAPI, EfficientNet model, Gemini, AI worker, and Angular apps
pwsh -NoProfile -File .\infrastructure\local-dev\Status.ps1
pwsh -NoProfile -File .\infrastructure\local-dev\Status.ps1 -Json

# Stop managed application processes (retains Docker containers, databases, photos, and queues)
pwsh -NoProfile -File .\infrastructure\local-dev\Stop.ps1
pwsh -NoProfile -File .\infrastructure\local-dev\Stop.ps1 -Infrastructure   # Also stops Docker Compose containers

# Graceful restart (reuses up-to-date JARs and dependencies unless -Rebuild is passed)
pwsh -NoProfile -File .\infrastructure\local-dev\Restart.ps1
pwsh -NoProfile -File .\infrastructure\local-dev\Restart.ps1 -Rebuild      # Force Maven & shared Angular rebuild
```

- `Start.ps1` is **idempotent**: repeated calls skip already-running managed processes, reuse existing up-to-date JARs, `ai-service/.venv`, and `node_modules`, and verify readiness.
- Port conflicts are detected before startup and reported with the conflicting PID/process name; unrelated processes are never terminated.

## Adopting an existing local installation

1. Keep your existing ignored root `.env`, PostgreSQL/RabbitMQ/MinIO volumes, and signing keys intact. Never regenerate existing database, RabbitMQ, MinIO, or JWT credentials.
2. Add the AI variables from [.env.example](../.env.example) (such as `AI_MODEL_DIR`, `AI_MINIO_ACCESS_KEY` / `AI_MINIO_SECRET_KEY`, `AI_WORKER_QUEUE=civicsignal.ai-analysis.events`, `AI_WORKER_RETRY_PREFIX=ai-analysis`, and optionally `GEMINI_ENABLED=true` + `GEMINI_API_KEY`) to your existing `.env` without modifying existing credentials.
3. All four internal signing identities (plus Auth JWT PEM) are validated and preserved:
   | Signing identity | `.env` override variables | Default under `.local-dev/` |
   | --- | --- | --- |
   | Auth access tokens | `AUTH_JWT_PRIVATE_KEY_LOCATION` (`file:///...`) | `auth-private.pem` |
   | Workflow directory lookup | `WORKFLOW_DIRECTORY_{PRIVATE,PUBLIC}_JWK_FILE` | `workflow-{private,public}.jwk` |
   | Notification directory lookup | `NOTIFICATION_DIRECTORY_{PRIVATE,PUBLIC}_JWK_FILE` | `notification-{private,public}.jwk` |
   | Auth-to-Workflow eligibility | `AUTH_ELIGIBILITY_{PRIVATE,PUBLIC}_JWK_FILE` | `auth-eligibility-{private,public}.jwk` |
   | AI workload (nearby + reassessment) | `AI_WORKLOAD_{PRIVATE,PUBLIC}_JWK_FILE` | `ai-workload-{private,public}.jwk` |
4. **Isolated RabbitMQ queues:** `Setup.ps1` / `Start.ps1` declare the standard topology plus two isolated lanes non-destructively:
   - `civicsignal.report-projection.{events,retry.2,retry.3,dlq}` (Workflow-to-Report projection)
   - `civicsignal.ai-analysis.{events,retry.2,retry.3,dlq}` (AI worker main, retry, and dead-letter routing)
   Legacy queues (`civicsignal.report.events`, `civicsignal.ai.events`, `civicsignal.notification.dlq`) and any historical messages inside them are **never** consumed, purged, or replayed.
5. **Privacy & external AI processing modes:**
   - **`MANUAL_APPROVAL` (safe default):** Newly submitted citizen reports run local EfficientNet classification first and fail closed for external Gemini (`EXTERNAL_PROCESSING_NOT_APPROVED`). A `MANAGER` or `ADMIN` must explicitly review all photos and description and confirm the three review checkboxes in the dashboard before asynchronous Gemini reassessment runs.
   - **`ACADEMIC_AUTO` (opt-in for controlled local academic testing with non-sensitive data only):** The citizen submission form displays a concise French notice explaining external AI processing and requests informed test-participant permission. Consented test reports automatically run EfficientNet classification, Gemini severity assessment, indicative MAD cost estimation, and dual-consented Gemini duplicate comparison without requiring the three manager approval checkboxes. Declined submissions stay local-only (`EXTERNAL_PROCESSING_NOT_APPROVED`). Image metadata (EXIF/GPS/XMP/IPTC) continues to be stripped, and citizen identities, precise coordinates, credentials, and private storage URLs are never sent externally. AI output never auto-validates, rejects, merges, or assigns reports.

## Troubleshooting

- **Port conflict:** Stop the reported unmanaged process from its terminal and rerun `Start.ps1`.
- **Missing EfficientNet model:** Set `AI_MODEL_DIR` in `.env` to the folder containing `model.onnx` and `artifact_checksums.sha256`, then run `Restart.ps1`.
- **Gemini unavailable:** Run `Status.ps1` to verify `envEnabled` and `keySet` (without exposing the key). Local classification, maps, workflow validation, and notifications continue to work even when Gemini is disabled or unavailable.
- **MinIO policy mismatch:** `provision_minio.py` enforces `report-photos` (`GetObject`/`PutObject`/`DeleteObject` on `reports/*`) for `REPORT_PHOTO_ACCESS_KEY` and read-only `ai-photos-readonly` (`GetObject` only on `reports/*`) for `AI_MINIO_ACCESS_KEY`.
- **Logs and worker ledger:** Check `.local-dev/*.log`, `.local-dev/*-error.log`, and `.local-dev/ai-worker.sqlite3`. Keep `.env` and `.local-dev/` out of Git.

## Testing password recovery locally (Mailpit)

`Start.ps1` starts a local **Mailpit** container (`127.0.0.1:1025` for SMTP, **`http://localhost:8025`** for the Web UI) alongside PostgreSQL, RabbitMQ, and MinIO without touching existing volumes or queues. By default in local development, `Applications.ps1` configures `auth-service` with `AUTH_EMAIL_ENABLED=true`, `SMTP_HOST=127.0.0.1`, `SMTP_PORT=1025`, `SMTP_FROM=no-reply@civicsignal.local`, `AUTH_PORTAL_BASE_URL=http://localhost:4200`, `AUTH_DASHBOARD_BASE_URL=http://localhost:4201`, and `AUTH_PASSWORD_RESET_EXPIRY_MINUTES=30` (override any of these in root `.env`).

To demonstrate or verify password recovery locally:
1. Open **« Mot de passe oublié ? »** from `http://localhost:4200/connexion` (citizen) or `http://localhost:4201/connexion` (municipal staff) and submit the account's email address.
2. Open **`http://localhost:8025`** in your browser to inspect the captured French CivicSignal password recovery email (no real external emails are sent).
3. Click the reset link in the email (`http://localhost:4200/reinitialiser-mot-de-passe?token=...` for citizens or `http://localhost:4201/reinitialiser-mot-de-passe?token=...` for staff), enter a new password (12–72 characters), and sign in with the new password.
4. Re-opening the same reset link confirms single-use enforcement (*« Ce lien de réinitialisation est invalide, déjà utilisé ou a expiré. »*).
