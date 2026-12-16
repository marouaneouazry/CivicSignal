# CI — Docker registry hardening

- Related work: [Issue #26](https://github.com/marouaneouazry/CivicSignal/issues/26) and [coordination with Yazid](https://github.com/marouaneouazry/CivicSignal/issues/26#issuecomment-7785335016).
- PR: [#51, draft against develop](https://github.com/marouaneouazry/CivicSignal/pull/51).
- Responsible developer and reviewer: Marouane and Yazid. GitHub review requested.
- Branch and base: `chore/ci-docker-registry` from `origin/develop` at `753725b`.
- Investigation date: December 16, 2026.

## Incident findings

| Failure | Observed cause and impact |
| --- | --- |
| Docker Hub throttling | Report failed while Buildx obtained a token to fetch `moby/buildkit:buildx-stable-1`. Auth, Workflow and Notification reported Hub 429 while pulling `testcontainers/ryuk:0.14.0`, wrapped in a Docker daemon error. The affected steps could not start their fixtures. The 429 at the token endpoint establishes throttling. It does not establish the six-hour pull quota as the cause. [PR #50 final-head Java run](https://github.com/marouaneouazry/CivicSignal/actions/runs/49898465142) |
| Docker authentication rejection | Report Buildx returned `authentication required - incorrect username or password` before Maven in two runs. Auth also logged a Docker HTTP 401 during Ryuk initialization on the final-head retry, after repeated 429s. The workflow had no explicit Docker login and the repository had no Actions secrets. The CI log does not establish which runner credentials, if any, caused the rejection. [Earlier Java run](https://github.com/marouaneouazry/CivicSignal/actions/runs/49898204074) · [Final-head retry](https://github.com/marouaneouazry/CivicSignal/actions/runs/49898465142/attempts/4) |
| HTTP 401 from Maven | Flyway metadata-prefix requests to GitHub Packages and the Redgate Maven feed emitted 401 warnings. Maven continued to compile and run tests. These endpoints are separate from Docker Hub and the warnings did not block dependency resolution in the observed runs. [Final-head Java run](https://github.com/marouaneouazry/CivicSignal/actions/runs/49898465142) |
| Disposable RabbitMQ startup | The schema and fixture contract tests passed. The broker suite failed before running its tests because `docker run` returned an error. The old fixture omitted Docker stderr, and the failure preceded port discovery and the AMQP readiness probe. The historical evidence cannot distinguish an implicit pull failure from an engine startup failure. [PR #50 RabbitMQ run](https://github.com/marouaneouazry/CivicSignal/actions/runs/49898465178) |

The provider responses can be temporary, but successive reruns reproduced the failures. CI lacked an explicit authentication path and combined image retrieval with container startup. PR #50 remains separate from this hardening change.

## Implementation and decisions

- Java fixture jobs and RabbitMQ CI can log in to Docker Hub with repository credentials before retrieving images. With neither secret present, jobs use runner defaults. A partial configuration or explicit login failure fails the job with no anonymous fallback. Fork PRs omit the credential step and still run the same tests.
- The preflight reuses an exact reference already available on the runner, otherwise pulls it with up to three attempts for HTTP 429, selected network errors or temporary upstream errors. Explicit pull-quota exhaustion, access denial and unknown errors fail without retries. Diagnostics use fixed categories and omit raw registry responses.
- The existing PostGIS and RabbitMQ digests, PostgreSQL and Ryuk versions, MinIO source release and image bases remain unchanged. BuildKit now uses the content digest from the [last successful baseline Java run](https://github.com/marouaneouazry/CivicSignal/actions/runs/49865024455). Registry manifest inspection confirmed the digest includes Linux AMD64. The existing MinIO Buildx cache configuration stays in place.
- On GitHub Actions the Python disposable broker starts with `--pull=never` after preflight. This separates registry access, Docker startup and AMQP readiness. Existing Testcontainers cleanup, required reports, random ports and isolation safeguards remain in effect.

## Affected files, contracts and migrations

- `.github/actions/docker-hub-auth/action.yml`, `.github/workflows/java.yml` and `.github/workflows/rabbitmq.yml` configure CI login and preflight.
- `infrastructure/ci/pull_images.py` and `infrastructure/ci/test_pull_images.py` implement and verify retrieval. When fixture images change, update the preflight list alongside the fixture references.
- `infrastructure/rabbitmq/broker_fixture.py` changes the disposable startup pull policy on hosted CI only. No application behavior, API or event contracts, database migrations, branch protections or persistent RabbitMQ state changed.

## Tests and CI

- Local `python -m unittest discover -s infrastructure/ci -v` passed six preflight tests. Actionlint and `git diff --check` passed.
- Local RabbitMQ preflight found the exact cached image. With `GITHUB_ACTIONS=true`, all ten contract and disposable broker tests passed, exercising the no-pull startup path with generated credentials and a Docker-assigned loopback port.
- Local Report preflight reused the pinned PostGIS, RabbitMQ and Ryuk references and successfully pulled the newly pinned BuildKit digest. This verifies retrieval without starting any service.
- The PR #50 retry was triggered on its existing head. Auth, Report, Workflow, Notification and RabbitMQ still failed. Gateway, Eureka, Angular and FastAPI checks passed. The Auth job logged fixture errors and skips, and its check remained red. [PR #50 checks](https://github.com/marouaneouazry/CivicSignal/pull/50/checks)
- Hosted CI at implementation commit `30c2357` verified the failure gates with runner defaults. Auth and Report stopped on registry access denial. Workflow and Notification stopped after three 429 responses. Gateway and Eureka passed. [Java run](https://github.com/marouaneouazry/CivicSignal/actions/runs/49902730968)
- RabbitMQ CI passed five contract and six preflight unit tests, then stopped at image retrieval after a 429 followed by registry access denial. Its broker suite did not run in that hosted attempt. The historical `docker run` error remains unclassified. Angular, FastAPI and GitGuardian passed on the implementation commit. [RabbitMQ run](https://github.com/marouaneouazry/CivicSignal/actions/runs/49902731022) · [Live PR #51 checks](https://github.com/marouaneouazry/CivicSignal/pull/51/checks)

## Security, blockers and integration

Marouane can create a dedicated, expiring [read-only Docker Hub personal access token](https://docs.docker.com/security/access-tokens/personal-access-tokens/) and enter both values interactively. Use the account username, not its email or password. Keep the token out of shell arguments, issue comments, `.env` and Git.

```powershell
gh secret set DOCKERHUB_USERNAME --repo marouaneouazry/CivicSignal
gh secret set DOCKERHUB_TOKEN --repo marouaneouazry/CivicSignal
```

Rerun the hardening PR checks after configuration and verify the login and required suites. Repository credentials were unavailable during implementation. Authentication helps with pull quotas and authentication failures. IP-based abuse limits can still apply to signed-in requests. If hosted throttling persists after configuration, evaluate a team-controlled authenticated pull-through cache or an approved digest-preserving mirror. [Docker Hub limits](https://docs.docker.com/docker-hub/usage/)

An approved integration of this CI change must reach PR #50's branch before its runs can use the new workflow. Until then, rerunning PR #50 uses its existing workflow. Keep the required checks blocking and leave the incident's persistent broker and queues untouched.
