# Windows local development

Marouane and Yazid each run their own local stack and keep their own credentials and key backups. If both developers use the same computer and Docker context, run one CivicSignal stack at a time. The scripts target the existing `civicsignal` Compose project and standard localhost ports.

## Prerequisites

- Windows with an NTFS checkout, PowerShell 7.4 or newer (`pwsh`), and Git.
- Docker Desktop running Linux containers through WSL2, a local Docker named-pipe context, and Compose 2.24 or newer.
- Java 21 JDK on PATH. If set, `JAVA_HOME` must point to a Java 21 JDK. The service wrappers provide Maven.
- Node.js 26 with npm 11. The repository CI uses Node 26.13.1 and the workspace specifies npm 11.20.0.
- Python 3.12 on PATH. The scripts install the local provisioning dependencies in an isolated virtual environment.
- Internet access on first run for the pinned Compose images and MinIO source build, Maven wrapper and dependencies, npm, and Python packages. OpenStreetMap tiles also require network access.

Run commands in PowerShell 7 from your checkout. Use the team's current `develop` as the integration baseline and work on your own task branch.

## First run

```powershell
.\infrastructure\local-dev\Setup.ps1
.\infrastructure\local-dev\Start.ps1
```

Setup creates an ignored root `.env` with random credentials when no file or existing CivicSignal volumes are present. It starts and waits for PostgreSQL/PostGIS, RabbitMQ and MinIO using the existing Compose stack, checks the four database owners and PostGIS, declares the current RabbitMQ topology, and verifies the private Report bucket and dedicated user. It also prepares signing keys and installs Angular dependencies from the lockfile. Keep a secure backup of `.env` and the signing identity files.

Start repeats the infrastructure checks, packages the Java services through their wrappers, builds the shared Angular library and starts the applications in dependency order. It waits for health endpoints, the two Angular servers and all five Eureka clients to register as UP. `-OfflineMaven` can be used after Maven has cached the necessary artifacts. Start still needs network access if other dependencies or images are missing.

The Java startup order is Eureka, Workflow, Auth, Report, Notification and Gateway. Workflow loads the municipal eligibility verifier and passes its health check before Auth starts sending eligibility requests or recovering pending outcomes. Report projection is set to `false` in the managed Report process.

| Local application | URL |
| --- | --- |
| Citizen portal | http://localhost:4200 |
| Municipal dashboard | http://localhost:4201 |
| API Gateway | http://localhost:8080/api |
| Eureka | http://localhost:8761 |
| RabbitMQ Management | http://localhost:15672 |
| MinIO console | http://localhost:9001 |

Open the Angular pages using **localhost** so the existing local Gateway URLs apply. Use a citizen account registered through the portal and a separately provisioned staff account for the dashboard. Setup does not create accounts, categories, reports or SMTP configuration. The MinIO credential check writes and removes one unique temporary probe under the authorized Report prefix. The Java services run their normal migrations on startup. The stack does not start FastAPI or train models.

## Adopt an existing setup

1. Keep your existing ignored root `.env`. Stop any manually launched Java and Angular apps from the terminals that started them. Leave Docker running.
2. Verify that `.env` still has the credentials used by the existing PostgreSQL roles, RabbitMQ user and MinIO administrator. Set `REPORT_PHOTO_ACCESS_KEY` and `REPORT_PHOTO_SECRET_KEY` to the existing dedicated Report user. For a fresh Report user on an existing stack, choose a new dedicated name and random secret and add both entries before setup. Loopback endpoints and the default bucket can use the values in [.env.example](../.env.example).
3. Point the following optional variables to existing files **before the first scripted start** if you already use these signing identities. Use absolute Windows paths for JWK files. Keep the files out of Git.

| Signing identity | Existing file settings | Default when omitted |
| --- | --- | --- |
| Auth access tokens | `AUTH_JWT_PRIVATE_KEY_LOCATION` as a local file URI | `.local-dev/auth-private.pem` |
| Workflow directory lookup | `WORKFLOW_DIRECTORY_PRIVATE_JWK_FILE`, `WORKFLOW_DIRECTORY_PUBLIC_JWK_FILE` | `.local-dev/workflow-{private,public}.jwk` |
| Notification directory lookups | `NOTIFICATION_DIRECTORY_PRIVATE_JWK_FILE`, `NOTIFICATION_DIRECTORY_PUBLIC_JWK_FILE` | `.local-dev/notification-{private,public}.jwk` |
| Auth-to-Workflow eligibility | `AUTH_ELIGIBILITY_PRIVATE_JWK_FILE`, `AUTH_ELIGIBILITY_PUBLIC_JWK_FILE` | `.local-dev/auth-eligibility-{private,public}.jwk` |

To get the Auth file URI, run `([uri](Resolve-Path -LiteralPath "$env:USERPROFILE/.civicsignal/auth-private.pem").Path).AbsoluteUri` and put the result in `.env`. Use regular PKCS#8 RSA PEM for Auth and matching RSA JWK files with the same `kid` per workload. The scripts validate keys, retain existing bytes, and restrict private files to the current Windows user. A configured key path must already exist. For a private JWK supplied without a public path, setup can write the matching public file at the default location. If the resulting pair does not match, restore the intended pair before starting.
4. Run Setup, then Start. The scripts use Compose's dotenv syntax and process-environment precedence. Clear stale shell overrides when unexpectedly picking up old settings. The existing `.env` is preserved byte for byte.

The scripts reuse existing Compose containers and refuse incompatible broker queues, public bucket policies, mismatched MinIO policies or an incorrectly privileged Report account. If existing values from the template are in use, setup warns and preserves them. Plan any credential rotation separately from setup.

After upgrading an existing local stack to municipal administration, stop the previously managed applications with `Stop.ps1`, then run Setup and Start. The scripts create the dedicated eligibility pair when missing and preserve existing signing identities. Auth receives the eligibility private key and uses the direct Workflow endpoint on port 8083. Workflow receives the matching public key with `WORKFLOW_ELIGIBILITY_ENABLED=true`. Provision the first administrator with the same Auth signing key and `auth_db` credentials used by Start. The administrator can then create departments, import the starter categories, and invite and activate staff in the dashboard. [Interactive Auth provisioning command](../backend/auth-service/README.md#provision-the-first-administrator)

## Stop, restart and troubleshoot

```powershell
.\infrastructure\local-dev\Stop.ps1                 # Managed Java and Angular processes only
.\infrastructure\local-dev\Stop.ps1 -Infrastructure # Also stop the three Compose services
docker compose ps
```

Let in-flight requests finish before stopping. The script terminates the recorded application process trees using process IDs and creation times under `.local-dev/`. It leaves unrelated processes alone. Both forms keep the Compose volumes and local credentials. Run Stop then Start after changing backend source or local environment settings. Start reuses running managed applications and Angular's dev servers watch frontend source. Setup and Start serialize provisioning with a local lock.

- **Occupied port or npm locked file.** Close the manual service or dev server using the reported port. Then retry. Look for application, build and npm logs in the ignored `.local-dev/` directory. Treat logs as local data.
- **Existing volumes with missing .env.** Restore your original dotenv backup. PostgreSQL and RabbitMQ do not reset existing credentials from new Compose variables.
- **Container startup.** Check Docker Desktop and `docker compose ps`. For a failed first MinIO build, check registry access and rerun `docker compose build minio`. Inspect specific service logs locally to diagnose health failures.
- **RabbitMQ topology mismatch.** Follow the [RabbitMQ migration notes](../infrastructure/rabbitmq/README.md#enable-the-runtime-issue-11) with the broker owner. Preserve existing queues and messages.
- **MinIO policy mismatch.** Inspect the configured Report bucket and user with the local MinIO administrator. The expected actions are GetObject, PutObject and DeleteObject only on `reports/*` in that bucket. A previously public bucket needs deliberate operator remediation before the script can use it.
- **Key access errors.** Run as the developer account that owns or can change the ACL of those files. If you are adopting files provided through a secure backup, restore them to a private path under your account.

The start script binds the apps to loopback, uses direct loopback service URLs, and sets Auth's non-Secure refresh cookie only in its local child process so Angular works over HTTP. Production application defaults and contracts remain unchanged. Use HTTPS, secure cookies, controlled workload credentials and key management for shared environments. Keep `.env` and `.local-dev/` out of Git and avoid printing rendered Compose settings, keys or credentials in tickets.
