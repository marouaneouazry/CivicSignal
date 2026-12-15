# Historical handoff — Issue #3 Auth schema

- Issue [#3](https://github.com/marouaneouazry/CivicSignal/issues/3); PR [#29](https://github.com/marouaneouazry/CivicSignal/pull/29) merged December 14, 2026; develop commit `8790e99b99ddc114c1474bac17858bec06be2992`. PR author Marouane. Issue remained open at initial audit.
- Verified merged CI: [Java](https://github.com/marouaneouazry/CivicSignal/actions/runs/49328069562), [Angular](https://github.com/marouaneouazry/CivicSignal/actions/runs/49328069516), [Python](https://github.com/marouaneouazry/CivicSignal/actions/runs/49328069611) — success.
- Auth Flyway PostgreSQL V1 creates users/roles/user_roles/refresh_tokens, generated lower-trimmed email uniqueness, BCrypt hash and SHA-256 digest constraints, session families/expiry/revocation and indexes. V2 seeds four roles. JPA entities/repositories/Hibernate validation.
- Files: backend/auth-service/pom.xml, src/main/resources/db/migration/V1__create_auth_schema.sql and V2__seed_auth_roles.sql, application.yml, entity/ and repository/ packages, AuthSchemaTest.java, .github/workflows/java.yml.
- PR reports PostgreSQL 17.12 Maven verify (1 test, no skips), uniqueness/constraints, migration and persistence across restart, Compose Auth health/Eureka. Latest Java CI also requires both Auth tests without skips.
- Only Auth writes auth_db; V1 expects no conflicting hand-created tables. Never store raw passwords or refresh values. Start Auth with configured datasource and persistent RSA key after #4. Rotation and logout #5; authorization #6 remain.
