# Auth Service persistence

Auth uses its configured `auth_db` datasource for Flyway and JPA. Start PostgreSQL with the repository Compose configuration and configure the local environment as described in the [root README](../../README.md). Flyway applies migrations on startup and Hibernate validates the result.

| Migration | Purpose |
| --- | --- |
| `V1__create_auth_schema.sql` | Creates accounts, roles, account-role associations, and refresh tokens. A generated email key enforces uniqueness after case folding and trimming spaces. Department IDs are logical references to Workflow. |
| `V2__seed_auth_roles.sql` | Seeds the four role names from architecture v2.1. |

The database accepts BCrypt password hashes and lowercase hex SHA-256 digests for opaque refresh tokens. Session family IDs, expiration, and timestamps support rotation and revocation. The Auth application flow will enforce refresh lifetime and perform rotation, reuse detection, and account disabling in follow-up work.

Run `./mvnw verify` on Linux/macOS or `.\mvnw.cmd verify` on Windows. The integration test uses a disposable PostgreSQL 17.12 container and generated credentials, separate from the Compose volume. It exercises fresh migrations, normalized email uniqueness, role and token constraints, Actuator health, and restart persistence. The test skips if Docker is unavailable. Run with Docker to verify the migration before shipping schema changes.
