# Windows Local Development & Portable Workstation Guide

CivicSignal runs reproducibly on any compatible Windows workstation using the standard `civicsignal` Docker Compose project, an ignored root `.env` file, repository-relative paths, and fixed localhost ports. The tracked scripts under `infrastructure/local-dev/` are the single supported setup and lifecycle workflow.

## 1. Prerequisites

| Tool | Required version | Install / verification notes |
| --- | --- | --- |
| Windows | Windows 10 / 11 on NTFS | Works from any drive letter, username, or directory path (including paths with spaces) |
| PowerShell | 7.4 or newer (`pwsh`) | `winget install Microsoft.PowerShell` — run via `pwsh -NoProfile -File ...` |
| Git | Git for Windows | `winget install Git.Git` |
| Java JDK | Java 21 (`java` and `javac`) | `winget install EclipseAdoptium.Temurin.21.JDK`; if `JAVA_HOME` is set, it must point to the same Java 21 JDK. Maven is bundled via `backend/*/mvnw.cmd` |
| Python | Python 3.12 | `winget install Python.Python.3.12` (CPU inference only; no PyTorch training dependencies or GPU required) |
| Node.js & npm | Node.js 26.x and npm 11.x | CI uses Node 26.13.1 and npm 11.20.0 |
| Docker Desktop | Linux containers (WSL2) + Compose 2.24+ | Must use the local Windows named-pipe context and be running before setup |

Check all prerequisites non-destructively before installing anything:

```powershell
pwsh -NoProfile -File .\infrastructure\local-dev\Setup.ps1 -CheckOnly
```

`Setup.ps1` never installs privileged system-wide software, modifies global execution policies, or reboots the machine.

## 2. Standard Local Endpoints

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
| Python Async AI Worker | Background process (no TCP port) | `Start.ps1` |
| PostgreSQL / PostGIS | `127.0.0.1:5432` | Docker Compose |
| RabbitMQ AMQP / Management | `127.0.0.1:5672` / `http://localhost:15672` | Docker Compose |
| MinIO S3 / Console | `127.0.0.1:9000` / `http://localhost:9001` | Docker Compose |
| Mailpit SMTP / Web UI | `127.0.0.1:1025` / `http://localhost:8025` | Docker Compose |

Open the Angular UIs on **`localhost`** (`http://localhost:4200`, `http://localhost:4201`) so loopback API Gateway CORS and cookies align automatically.

## 3. EfficientNet-B0 ONNX Model Portability

Trained model weights stay strictly outside Git and are never redistributed publicly without license clearance.

- **Authorized source bundle (Google Drive):** `MyDrive/CivicSignal/models/classification/v1`
- **Model version:** `efficientnet_b0_cls_v1`
- **Portable default location checked automatically by `Setup.ps1`:**
  `%LOCALAPPDATA%\CivicSignal\models\classification\v1`
  (Any local folder outside the repository also works via `-ModelDir` or `AI_MODEL_DIR` in `.env`.)
- **Required artifact files:**
  1. `model.onnx` — expected SHA-256: `400800ad4c842a0efc8cf1bca634895873b9853c6ff677a933a3cd78500ab739`
  2. `class_mapping.json` — canonical class order `POTHOLE`, `WASTE`, `STREETLIGHT`, `OTHER`
  3. `preprocessing.json` — RGB, EXIF orientation, 224×224 aspect-ratio-preserving letterbox, ImageNet normalization
  4. `model_metadata.json` — temperature scaling (`1.90588`), confidence threshold (`0.4`), `CPUExecutionProvider`, `ORT_ENABLE_EXTENDED`
  5. `artifact_checksums.sha256` — SHA-256 manifest covering every required artifact
  - Recommended alongside the bundle: `MODEL_CARD.md`, `evaluation_metrics.json`, `dataset_manifest_checksums.json`

### Configuring, verifying, or relocating the model

- **From an extracted folder:**
  ```powershell
  pwsh -NoProfile -File .\infrastructure\local-dev\Setup.ps1 -ModelDir "C:\Users\<you>\AppData\Local\CivicSignal\models\classification\v1"
  ```
- **From a downloaded `.zip` archive** (safely extracts with zip-slip protection into `%LOCALAPPDATA%\CivicSignal\models\classification\v1` and verifies all checksums):
  ```powershell
  pwsh -NoProfile -File .\infrastructure\local-dev\Setup.ps1 -ModelArchive "C:\Users\<you>\Downloads\classification-v1.zip"
  ```
- **Relocating or updating later:** Move the verified folder, re-run `Setup.ps1 -ModelDir "<new-path>"` (which writes forward-slash `AI_MODEL_DIR=...` into `.env` and verifies every checksum in `artifact_checksums.sha256`), then run `Restart.ps1`.
- **Missing or corrupted model behavior:** `Setup.ps1` fails safely if a supplied bundle has missing files or SHA-256 mismatches. At runtime, `ai-service` verifies `artifact_checksums.sha256` on startup (`AI_VERIFY_CHECKSUMS=true`), refuses to fabricate predictions if the model is absent, and `Start.ps1` skips `ai-worker` with a clear warning until a valid bundle is configured.

## 4. Onboarding a Fresh Windows Workstation

1. **Clone and switch to `develop`:**
   ```powershell
   git clone https://github.com/marouaneouazry/CivicSignal.git
   Set-Location CivicSignal
   git switch develop
   ```
2. **Place or archive the authorized EfficientNet-B0 bundle** as described in Section 3.
3. **Run one-time setup from the repository root:**
   ```powershell
   pwsh -NoProfile -File .\infrastructure\local-dev\Setup.ps1
   ```
   What `Setup.ps1` performs idempotently:
   - Verifies PowerShell 7.4+, Git, Java 21 JDK (`JAVA_HOME`), Maven wrappers, Python 3.12, Node.js 26 / npm 11, and Docker Desktop Linux engine + Compose 2.24+.
   - Creates the ignored root `.env` from `.env.example` with distinct random 256-bit local credentials (PostgreSQL service owners, RabbitMQ, MinIO root, dedicated Report MinIO user, dedicated read-only AI MinIO user) and enables local Mailpit email delivery (`AUTH_EMAIL_ENABLED=true`). Enforces current-user-only NTFS ACLs.
   - Verifies the EfficientNet-B0 bundle (`artifact_checksums.sha256`, `model.onnx` SHA-256, `model_metadata.json`, `class_mapping.json`).
   - Optionally configures `GEMINI_API_KEY` once via hidden console input (`Read-Host -AsSecureString`, never printed or logged) and lets you choose between `MANUAL_APPROVAL` (safe default) and `ACADEMIC_AUTO` (local academic testing only).
   - Generates five distinct 3072-bit RSA signing identities under ignored `.local-dev/` with user-only ACLs.
   - Builds the pinned MinIO image on first run, starts `postgres`, `rabbitmq`, `minio`, and `mailpit` (`--no-recreate --wait`), verifies all four PostgreSQL DB owners and PostGIS, declares the RabbitMQ topology including isolated `report-projection` and `ai-analysis` lanes, and verifies private MinIO policies.
   - Creates `.local-dev/python` and `ai-service/.venv` (runtime inference dependencies only; no PyTorch/training packages), runs locked `npm ci`, builds the shared Angular library, and packages all six Java JARs via `./mvnw.cmd`.
   - Non-interactive flags available for scripted setup: `-NonInteractive`, `-ModelDir <path>`, `-ModelArchive <zip>`, `-EnableGemini`, `-DisableGemini`, `-ExternalProcessingMode MANUAL_APPROVAL|ACADEMIC_AUTO`, `-SkipMavenBuild`, `-OfflineMaven`, `-CheckOnly`.

4. **Create the first municipal administrator account (fresh database only):**
   ```powershell
   pwsh -NoProfile -File .\infrastructure\local-dev\Bootstrap-Admin.ps1
   ```
   - Uses Auth Service's built-in `bootstrap-admin` CLI interactively with hidden password entry.
   - Runs Flyway migrations on `auth_db`, serializes concurrent bootstrap attempts in PostgreSQL, records an Auth audit entry, and refuses to overwrite if any administrator already exists.

5. **Start the complete application:**
   ```powershell
   pwsh -NoProfile -File .\infrastructure\local-dev\Start.ps1
   ```

6. **Configure municipal departments, categories, and staff accounts:**
   - Sign in as the administrator at `http://localhost:4201`.
   - Create municipal departments (e.g., *Service de voirie*, *Propreté urbaine*, *Éclairage public*).
   - Import or activate the starter report categories (`POTHOLE`, `WASTE`, `STREETLIGHT`).
   - Issue invitations for `MANAGER` and `AGENT` accounts, share each invitation link privately so the staff member sets their password, assign an active department, and activate each staff account.
   - Citizens self-register directly at `http://localhost:4200/inscription`.

## 5. Gemini Configuration & External Processing Modes

Gemini is completely optional. Without a key (`GEMINI_ENABLED=false`), CivicSignal runs 100% locally with EfficientNet-B0 classification, PostGIS + SHA-256 duplicate evidence, and French manual-review fallbacks.

When you choose to enable Gemini in the ignored root `.env` (either interactively via `Setup.ps1` or by editing `.env` once):

```dotenv
GEMINI_ENABLED=true
GEMINI_API_KEY=<paste-your-key-once>
GEMINI_MODEL=gemini-3.5-flash-lite
GEMINI_TIMEOUT_SECONDS=20
GEMINI_MAX_RETRIES=2
AI_WORKER_ALLOW_EXTERNAL_GEMINI=true
# Safe default: MANUAL_APPROVAL. Use ACADEMIC_AUTO only for controlled local academic testing with non-sensitive data.
AI_EXTERNAL_PROCESSING_MODE=MANUAL_APPROVAL
DUPLICATE_DETECTION_ENABLED=true
DUPLICATE_GEMINI_ENABLED=false
```

- **Secret isolation:** `Start.ps1` passes `GEMINI_API_KEY` **only** to server-side `ai-service` and `ai-worker` processes (explicitly cleared from Java processes, never exposed to Angular or console/status output).
- **`MANUAL_APPROVAL` (safe default):** Newly submitted citizen reports receive local EfficientNet classification only (`EXTERNAL_PROCESSING_NOT_APPROVED`). A `MANAGER` or `ADMIN` must explicitly review all photos and description and confirm the three checkboxes in the dashboard before Gemini reassessment runs.
- **`ACADEMIC_AUTO` (explicit academic testing opt-in):** The citizen portal shows a concise French notice explaining external AI processing and requests informed test-participant permission. Consented test reports automatically run EfficientNet + Gemini severity + indicative MAD cost + dual-consented Gemini duplicate comparison (`DUPLICATE_GEMINI_ENABLED=true`, `AI_WORKER_ALLOW_EXTERNAL_GEMINI=true`). Declined reports stay strictly local. EXIF/GPS metadata is always stripped, and citizen identities, precise coordinates, credentials, and private storage URLs are never sent externally. AI output never auto-validates, rejects, merges, or assigns reports.
- **Missing or invalid key:** `Start.ps1` and `Status.ps1` emit a safe non-secret warning while keeping local EfficientNet classification and manual municipal review operational.

## 6. Daily Commands

```powershell
# Start infrastructure + 6 Java services + FastAPI AI + AI worker + Portal + Dashboard
pwsh -NoProfile -File .\infrastructure\local-dev\Start.ps1

# Check infrastructure, Java services, Eureka, EfficientNet model, Gemini, AI worker consumers, and frontends
pwsh -NoProfile -File .\infrastructure\local-dev\Status.ps1
pwsh -NoProfile -File .\infrastructure\local-dev\Status.ps1 -Json

# Graceful stop (keeps Docker containers, databases, photos, and queues intact)
pwsh -NoProfile -File .\infrastructure\local-dev\Stop.ps1
pwsh -NoProfile -File .\infrastructure\local-dev\Stop.ps1 -Infrastructure   # Also stops Compose containers (keeps volumes)

# Graceful restart (skips unchanged builds unless -Rebuild is passed)
pwsh -NoProfile -File .\infrastructure\local-dev\Restart.ps1
pwsh -NoProfile -File .\infrastructure\local-dev\Restart.ps1 -Rebuild
```

- `Start.ps1` and `Setup.ps1` are **idempotent**: repeated runs reuse existing `.env`, signing keys, Docker volumes, Python venvs, `node_modules`, and up-to-date JARs/Angular builds.
- Port conflicts are detected before launching applications and report the conflicting process name and PID without terminating unrelated processes.
- `Status.ps1` verifies `ai-worker` process health, ledger/startup initialization, and isolated RabbitMQ queue readiness (`workerReady` / `queueDeclared` / `pending`) in addition to FastAPI `/ai/ready` checksum verification — it does not treat an HTTP `/ai/health` response alone as proof of a working AI pipeline.

## 7. Adopting an Existing Workstation

1. Keep your existing ignored root `.env`, PostgreSQL/RabbitMQ/MinIO volumes, and signing keys intact. **Never** run `docker compose down -v` or regenerate credentials for existing volumes.
2. Re-running `Setup.ps1` on an existing workstation preserves every existing secret, Gemini key, and `AI_EXTERNAL_PROCESSING_MODE` setting, appending only missing default keys from `.env.example`.
3. All five RSA signing identities are validated and preserved without rotation:
   | Signing identity | `.env` override variables | Default under `.local-dev/` |
   | --- | --- | --- |
   | Auth access tokens | `AUTH_JWT_PRIVATE_KEY_LOCATION` (`file:///...`) | `auth-private.pem` |
   | Workflow directory lookup | `WORKFLOW_DIRECTORY_{PRIVATE,PUBLIC}_JWK_FILE` | `workflow-{private,public}.jwk` |
   | Notification directory lookup | `NOTIFICATION_DIRECTORY_{PRIVATE,PUBLIC}_JWK_FILE` | `notification-{private,public}.jwk` |
   | Auth-to-Workflow eligibility | `AUTH_ELIGIBILITY_{PRIVATE,PUBLIC}_JWK_FILE` | `auth-eligibility-{private,public}.jwk` |
   | AI workload (nearby + reassessment) | `AI_WORKLOAD_{PRIVATE,PUBLIC}_JWK_FILE` | `ai-workload-{private,public}.jwk` |
4. **Isolated RabbitMQ lanes:** `Setup.ps1` / `Start.ps1` declare `civicsignal.report-projection.{events,retry.2,retry.3,dlq}` and `civicsignal.ai-analysis.{events,retry.2,retry.3,dlq}` non-destructively. Legacy queues (`civicsignal.report.events`, `civicsignal.ai.events`, `civicsignal.notification.dlq`) are never consumed, purged, or replayed.
5. **Dotenv path & special-character rules:** Always use forward slashes in `.env` paths (for example `AI_MODEL_DIR=C:/Users/Alice Smith/AppData/Local/CivicSignal/models/classification/v1`) and single quotes around values containing spaces or `$` characters.

## 8. Testing Password Recovery Locally (Mailpit)

`Start.ps1` runs a local **Mailpit** container (`127.0.0.1:1025` SMTP, **`http://localhost:8025`** Web UI). On fresh checkouts `Setup.ps1` sets `AUTH_EMAIL_ENABLED=true` in local `.env` (while `.env.example` stays `false` for CI).

1. Click **« Mot de passe oublié ? »** on `http://localhost:4200/connexion` (citizen) or `http://localhost:4201/connexion` (municipal staff) and submit the account's email address.
2. Open **`http://localhost:8025`** to read the captured French CivicSignal password recovery email (no real external emails are sent).
3. Click the reset link (`http://localhost:4200/reinitialiser-mot-de-passe?token=...` or `http://localhost:4201/reinitialiser-mot-de-passe?token=...`), set a new password (12–72 characters), and verify sign-in with the new password while the old password is rejected.
4. Re-open the same reset link to verify single-use rejection (*« Ce lien de réinitialisation est invalide, déjà utilisé ou a expiré. »*).

## 9. Safe Smartphone Testing (Local Academic Network)

By default, **every CivicSignal service binds strictly to `127.0.0.1`** (loopback only). Keep loopback defaults whenever you are not actively demonstrating on a phone.

### Key technical and security constraints

1. **Same-origin API routing:** Both Angular apps automatically route API calls to same-origin `/api` whenever `location.hostname` is not `localhost` (only `http://localhost:4200` and `http://localhost:4201` call `http://localhost:8080/api` directly). A single reverse proxy serving `/` → `http://127.0.0.1:4200` and `/api/*` → `http://127.0.0.1:8080` therefore handles both UI and API without modifying Angular code.
2. **HTTPS secure-context requirement:** Mobile Chrome and Safari disable browser **geolocation (`navigator.geolocation`)** and restrict **camera capture** on plain HTTP LAN IP addresses (`http://192.168.x.x`). Plain HTTP over Wi-Fi also exposes login tokens and citizen photos in cleartext on the local network. Use **local HTTPS**, not plain HTTP.
3. **Never expose infrastructure or internal services:** Keep PostgreSQL (`5432`), RabbitMQ (`5672`/`15672`), MinIO (`9000`/`9001`), Mailpit (`1025`/`8025`), Eureka (`8761`), FastAPI (`8002`), and internal Java ports (`8081`–`8084`) strictly bound to `127.0.0.1`. Expose **only** the single HTTPS reverse proxy endpoint for the citizen portal and `/api`.

### Recommended opt-in procedure (Trusted Local HTTPS Reverse Proxy)

1. Connect the Windows PC and the test smartphone to the same **trusted private Wi-Fi network** (never a public or campus guest Wi-Fi where peer traffic is untrusted).
2. Generate a locally trusted TLS certificate for your PC's LAN IP (for example `192.168.1.50`) using `mkcert`, and install the `mkcert` root CA certificate on the test smartphone (remove it after testing).
3. Run a minimal local HTTPS reverse proxy (for example Caddy) listening **only** on your PC's LAN IP port `8443` and forwarding to loopback:
   ```caddyfile
   https://192.168.1.50:8443 {
       tls ./certs/192.168.1.50.pem ./certs/192.168.1.50-key.pem
       handle /api/* {
           reverse_proxy http://127.0.0.1:8080
       }
       handle {
           reverse_proxy http://127.0.0.1:4200
       }
   }
   ```
   - Configure `AUTH_ALLOWED_ORIGINS` on `api-gateway` and `auth-service` to include **only** `https://192.168.1.50:8443` alongside the existing localhost origins, and keep `AUTH_REFRESH_COOKIE_SECURE=true` for HTTPS sessions (do not weaken cookie security or CSRF/Origin checks).
4. Add a temporary Windows Defender Firewall inbound rule for TCP `8443` scoped strictly to the **Private** network profile, and **disable or remove** the rule and stop the proxy as soon as the demo finishes.
5. **Privacy during smartphone demos:** Photograph only non-sensitive urban infrastructure (avoid faces, license plates, house numbers, or private personal property). If testing with private photos, keep `AI_EXTERNAL_PROCESSING_MODE=MANUAL_APPROVAL` so photos stay local-only on MinIO.

> **Alternative without LAN firewall changes (Android USB):** Connect an Android test phone via USB debugging and run `adb reverse tcp:4200 tcp:4200` and `adb reverse tcp:8080 tcp:8080`. The phone can then open `http://localhost:4200` directly over USB as a browser secure context (geolocation and camera work) with **zero** LAN exposure or firewall changes.

## 10. Troubleshooting

- **Missing or wrong tool version:** Run `pwsh -NoProfile -File .\infrastructure\local-dev\Setup.ps1 -CheckOnly` for exact version diagnostics and install commands.
- **Port conflict on startup:** `Start.ps1` lists the conflicting port, process name, and PID without terminating unrelated processes. Stop the conflicting process from its own terminal and retry.
- **Missing or corrupted EfficientNet model:** Run `pwsh -NoProfile -File .\infrastructure\local-dev\Setup.ps1 -ModelDir "<path>"` to verify `artifact_checksums.sha256` and `model.onnx`, then run `Restart.ps1`.
- **Gemini unavailable or rate-limited:** Run `Status.ps1` to verify `envEnabled`, `keySet`, and `available` without exposing the key. Local EfficientNet classification, maps, workflow validation, and notifications continue working with French manual-review fallbacks.
- **Database credential or volume mismatch:** If Docker already has a `civicsignal` volume while `.env` is missing, `Setup.ps1` stops instead of generating mismatched passwords. Restore your `.env` backup before retrying.
- **Logs and runtime state:** Inspect `.local-dev/*.log`, `.local-dev/*-error.log`, and `.local-dev/ai-worker.sqlite3`. Never commit `.env` or `.local-dev/`.
