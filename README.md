# CivicSignal

CivicSignal is an academic engineering platform for reporting urban infrastructure issues and coordinating municipal interventions in Casablanca. Citizens submit geo-located reports with private photos and track resolution; municipal administrators, managers, and field agents triage, validate, assign, and resolve cases through role-based dashboards and interactive maps.

The platform combines a **local CPU EfficientNet-B0 ONNX image classifier** (`efficientnet_b0_cls_v1`) with an optional, fail-closed **Gemini multimodal Flash** provider (`gemini-3.5-flash-lite`) for severity assessment, indicative repair cost estimation in Moroccan dirhams (MAD), and duplicate report comparison alongside PostGIS spatial lookup and exact SHA-256 photo matching.

## Architecture

```mermaid
flowchart LR
    Portal["Citizen Portal · Angular · 4200"] -->|"/api"| Gateway["API Gateway · 8080"]
    Dashboard["Municipal Dashboard · Angular · 4201"] -->|"/api"| Gateway
    Shared["Shared Angular Library"] --> Portal
    Shared --> Dashboard
    Gateway <-->|Discovery| Eureka["Eureka · 8761"]
    Gateway --> Auth["Auth · 8081"]
    Gateway --> Report["Report · 8082"]
    Gateway --> Workflow["Workflow · 8083"]
    Gateway --> Notification["Notification · 8084"]
    Gateway --> AI["FastAPI AI · 8002"]
    Auth --> AuthDB[("auth_db")]
    Auth -->|SMTP · 1025| Mailpit["Mailpit · 8025"]
    Report --> ReportDB[("report_db · PostGIS")]
    Report -->|Private S3| MinIO["MinIO · 9000"]
    Workflow --> WorkflowDB[("workflow_db")]
    Notification --> NotificationDB[("notification_db")]
    Report -->|Events| RabbitMQ["RabbitMQ · 5672"]
    RabbitMQ --> Workflow
    RabbitMQ --> Notification
    RabbitMQ --> Report
    RabbitMQ -->|Isolated AI lane| Worker["AI Worker · Python"]
    Worker -->|Read-only S3| MinIO
    Worker -->|RS256 nearby / reassessment| Report
    Worker --> Workflow
    Worker -->|ONNX CPU + optional Gemini| AI
```

Java services register with Eureka and own separate PostgreSQL databases with Flyway migrations. FastAPI and the asynchronous AI worker stay outside Eureka and communicate through authenticated internal APIs and isolated RabbitMQ queues (`civicsignal.ai-analysis.*`).

## Required Software (Windows)

| Tool | Required version | Notes |
| --- | --- | --- |
| Windows | Windows 10 / 11 (NTFS volume) | Works from any drive letter, username, or path containing spaces |
| PowerShell | 7.4 or newer (`pwsh`) | Run scripts via `pwsh -NoProfile -File ...` |
| Git | Current Git for Windows | Used for repository clone and branch management |
| Java JDK | Java 21 (`java` and `javac`) | `JAVA_HOME`, if set, must match Java 21. Each service includes `./mvnw.cmd` |
| Python | Python 3.12 | Used for local provisioning and `ai-service/.venv` (CPU inference only; no GPU needed) |
| Node.js & npm | Node.js 26.x and npm 11.x | CI uses Node 26.13.1 and npm 11.20.0 |
| Docker Desktop | Linux containers (WSL2) + Compose 2.24+ | Must be running before setup and startup |

Verify prerequisites on any Windows machine without modifying files:

```powershell
pwsh -NoProfile -File .\infrastructure\local-dev\Setup.ps1 -CheckOnly
```

## Quick Start (Fresh Windows Workstation)

### 1. Clone the repository

```powershell
git clone https://github.com/marouaneouazry/CivicSignal.git
Set-Location CivicSignal
git switch develop
```

### 2. Obtain the EfficientNet-B0 ONNX model bundle

Model weights are kept outside Git. Obtain the authorized team bundle from Google Drive:

- **Google Drive folder:** `MyDrive/CivicSignal/models/classification/v1` (`efficientnet_b0_cls_v1`)
- **Required files:** `model.onnx`, `class_mapping.json`, `preprocessing.json`, `model_metadata.json`, `artifact_checksums.sha256` (recommended: `MODEL_CARD.md`)
- **Expected `model.onnx` SHA-256:** `400800ad4c842a0efc8cf1bca634895873b9853c6ff677a933a3cd78500ab739`
- **Portable default location:** `%LOCALAPPDATA%\CivicSignal\models\classification\v1` (or any local folder outside the repository)

Extract the bundle there (or keep it as a `.zip` archive to import during setup). Never commit model weights or private credentials.

### 3. Run one-time setup

```powershell
# Interactive setup (checks tools, creates .env with random credentials, verifies model bundle,
# optionally stores GEMINI_API_KEY once via hidden input, provisions Docker/DB/RabbitMQ/MinIO/keys,
# installs Python & Angular deps, and packages the six Java services)
pwsh -NoProfile -File .\infrastructure\local-dev\Setup.ps1

# Or pass an extracted folder or local .zip archive directly:
pwsh -NoProfile -File .\infrastructure\local-dev\Setup.ps1 -ModelDir "C:\path\to\classification\v1"
pwsh -NoProfile -File .\infrastructure\local-dev\Setup.ps1 -ModelArchive "C:\Downloads\classification-v1.zip"
```

- **Gemini is optional:** You can skip the API key and run CivicSignal offline with local EfficientNet-B0 classification and manual municipal severity review. If you configure `GEMINI_API_KEY` during setup (or once in the ignored root `.env`), it is stored locally with user-only NTFS permissions and loaded automatically on every startup.
- **External AI modes:** `MANUAL_APPROVAL` is the safe default (manager 3-checkbox review before any external Gemini call). `ACADEMIC_AUTO` is an explicit opt-in for controlled local academic testing with non-sensitive data and citizen consent.
- **Existing workstations:** Re-running `Setup.ps1` preserves existing `.env` credentials, Gemini keys, signing keys, Docker volumes, and databases.

### 4. Provision the first municipal administrator (fresh install only)

```powershell
pwsh -NoProfile -File .\infrastructure\local-dev\Bootstrap-Admin.ps1
```

This runs Auth Service's interactive `bootstrap-admin` CLI against `auth_db` with hidden password input (no hardcoded password, no database backdoor; refuses if any admin already exists).

### 5. Start CivicSignal

```powershell
pwsh -NoProfile -File .\infrastructure\local-dev\Start.ps1
```

Subsequent sessions require only `Start.ps1`.

### 6. Initial municipal setup (fresh database)

1. Open the **Municipal Dashboard** at [http://localhost:4201](http://localhost:4201) and sign in with the administrator account created in Step 4.
2. Open **Administration** to create municipal **departments**, import or configure starter **categories** (`POTHOLE`, `WASTE`, `STREETLIGHT`), and issue **staff invitations** for `MANAGER` and `AGENT` accounts (assigning each to an active department before activating).
3. Citizens self-register directly through the **Citizen Portal** at [http://localhost:4200](http://localhost:4200).

## Daily Lifecycle Commands

```powershell
pwsh -NoProfile -File .\infrastructure\local-dev\Start.ps1                 # Start full stack (idempotent)
pwsh -NoProfile -File .\infrastructure\local-dev\Status.ps1                # Full health, model, Gemini & worker status
pwsh -NoProfile -File .\infrastructure\local-dev\Status.ps1 -Json          # Machine-readable status
pwsh -NoProfile -File .\infrastructure\local-dev\Restart.ps1               # Graceful restart (reuses built artifacts)
pwsh -NoProfile -File .\infrastructure\local-dev\Restart.ps1 -Rebuild      # Rebuild Maven JARs + Angular shared lib
pwsh -NoProfile -File .\infrastructure\local-dev\Stop.ps1                  # Stop apps (retains Docker & data)
pwsh -NoProfile -File .\infrastructure\local-dev\Stop.ps1 -Infrastructure  # Also stop Docker containers (retains volumes)
```

## Local Application URLs

| Component | Address | Purpose |
| --- | --- | --- |
| Citizen Portal | [http://localhost:4200](http://localhost:4200) | Citizen registration, reporting, maps, tracking, profile & password recovery |
| Municipal Dashboard | [http://localhost:4201](http://localhost:4201) | Admin, Manager & Agent review, AI analysis, duplicate review, maps & profile |
| API Gateway | [http://localhost:8080/api](http://localhost:8080/api) | Unified authenticated API entry point (`/actuator/health`) |
| Eureka Discovery | [http://localhost:8761](http://localhost:8761) | Java microservice registry |
| FastAPI AI Service | [http://localhost:8002/ai/ready](http://localhost:8002/ai/ready) | Local EfficientNet-B0 ONNX + optional Gemini severity/cost/duplicates |
| Mailpit Web UI | [http://localhost:8025](http://localhost:8025) | Local inbox capturing password-recovery emails (SMTP `127.0.0.1:1025`) |
| RabbitMQ Management | [http://localhost:15672](http://localhost:15672) | Broker queues (`civicsignal.ai-analysis.*`, `civicsignal.report-projection.*`) |
| MinIO Console | [http://localhost:9001](http://localhost:9001) | Private report photo bucket (`civicsignal-report-photos`) |

## Local Password Recovery (Mailpit)

1. Click **« Mot de passe oublié ? »** on `http://localhost:4200/connexion` (citizen) or `http://localhost:4201/connexion` (municipal staff) and submit the account email.
2. Open [http://localhost:8025](http://localhost:8025) to view the captured French CivicSignal password recovery email.
3. Follow the single-use reset link, set a new password (12–72 characters), and sign in.

## Documentation & Troubleshooting

- [Windows Local Development, Model Portability & Smartphone Testing Guide](docs/LOCAL-DEVELOPMENT.md) — detailed setup, model relocation, existing-workstation adoption, safe smartphone LAN testing, and troubleshooting
- [Hybrid AI Setup & Privacy Guide](ai-service/docs/HYBRID_AI_SETUP.md) — EfficientNet-B0 runtime invariants, Gemini configuration, `MANUAL_APPROVAL` vs `ACADEMIC_AUTO`, and isolated RabbitMQ worker details
- [API & Event Contracts](docs/API-CONTRACTS.md) — REST endpoints, authentication, and RabbitMQ event schemas
- [Architecture UML v2.1 (PDF)](docs/CivicSignal_Conception_UML_Architecture_PFA_EMSI.pdf) and [Cahier des charges v2.0 (PDF)](docs/CivicSignal_Cahier_des_charges_PFA_EMSI%20%281%29.pdf)
- [Team Responsibilities](docs/TEAM.md), [Contribution Guide](CONTRIBUTING.md), and [Agent Instructions](AGENTS.md)
