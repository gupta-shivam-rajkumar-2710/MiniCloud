# MiniCloud

**A local, single-operator deployment platform inspired by Railway and Vercel.** Build a trusted GitHub repository into a Docker image, launch a candidate container, activate it only after an HTTP health check, inspect release logs, and roll back to a retained image.

This is a real local control-plane prototype, not a public multi-tenant hosting service. The default database is SQLite; PostgreSQL is optional. The dependency-free dashboard is served directly by FastAPI, so no Node.js build is required.

## What is implemented

- Dashboard with project and deployment counters, project creation, release history, build logs and runtime log snapshots.
- Public HTTPS GitHub repositories with a root Dockerfile, plus a bundled sample application.
- Durable SQL-backed deployment queue; at most one pending release per project, one host worker at a time.
- Git commit tracking, Docker image builds, bounded command output and timeouts.
- Resource-limited runtime containers published on loopback-only ports.
- HTTP 2xx startup health checks, transactional activation, previous-release preservation on candidate failure, retained-image rollback.
- Worker interruption recovery and old-container cleanup; active container status refresh.
- Random local operator token, API request validation and OpenAPI documentation.

## Quick start (macOS or Linux)

Prerequisites: Python 3.11+, Git, and Docker Desktop (macOS) or Docker Engine (Linux). Start Docker first and confirm `docker info` works. Internet access is needed for package installation, GitHub clones and initial Docker image pulls. Run the following commands from the extracted `minicloud` folder.

**Terminal 1 — API and dashboard**

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m minicloud.cli token
python -m uvicorn minicloud.main:app --host 127.0.0.1 --port 8000
```

Copy the operator token privately, then open <http://127.0.0.1:8000> and paste it into the unlock dialog. Do not share the token.

**Terminal 2 — deployment worker** (same project folder)

```bash
source .venv/bin/activate
python -m minicloud.worker
```

1. Click **New project** and enter a name such as `hello-cloud`.
2. Select **Built-in demo**, then **Create project**.
3. Click **Deploy**. The release moves from queued to building to starting to succeeded.
4. Click **Open app** when the release is active. The bundled app should display “Deployed on MiniCloud”.
5. Deploy again, select the first successful release, and click **Rollback**. A new release should start from the original image without rebuilding it.

The initial build may take a while because Docker must download the Python base image. Keep the worker running while deploying and monitoring.

## Deploy your own application

Create a project using a trusted public repository URL such as `https://github.com/OWNER/REPOSITORY`, its branch, its internal HTTP port, and an HTTP health path. The repository must have a root `Dockerfile` and run an HTTP server on `0.0.0.0` at the selected port. The health endpoint must return an HTTP 2xx status without authentication or redirection. Private repositories, build arguments, custom environment variables and persistent volumes are not supported in this version. Use a `.dockerignore` in your repository to exclude `.git`, local secrets and other unnecessary files. Do not include credentials in a Git URL, Dockerfile, image or application logs.

## Optional: PostgreSQL instead of SQLite

Before running the API and worker (or after stopping both), start the database:

```bash
docker compose up -d postgres
```

In **both terminals**, from the same project folder and activated virtual environment, set:

```bash
export DATABASE_URL='postgresql+psycopg://minicloud:minicloud_local_dev@127.0.0.1:5433/minicloud'
```

Then start the API and worker normally. This creates a new database; existing SQLite data is not migrated. The Compose password is intentionally local-development-only. Do not expose this database to the internet. Use a different `MINICLOUD_STATE_DIR` for a separate independent installation/database so container names and the worker lock remain isolated.

## Architecture

```mermaid
flowchart TD
    U[Browser dashboard] -->|Authenticated REST| A[FastAPI control plane]
    A --> D[(SQLite / PostgreSQL)]
    D -->|Claim queued release| W[Single deployment worker]
    W --> G[Git clone / bundled demo]
    G --> B[Docker build]
    B --> C[Candidate container]
    C --> H{HTTP health check}
    H -->|Pass| P[Atomically promote release]
    H -->|Fail| F[Remove candidate / keep old release]
    P --> D
    F --> D
    W -->|Logs and status| D
    U -->|Open localhost port| C
```

The API never needs the Docker socket. The worker runs as a separate local process with access to the host's Docker CLI. The database is both deployment history and durable job queue: a conditional update claims one job, a partial unique index prevents concurrent pending releases for one project, and activation changes the project pointer and release status together. Rollback creates a new release using a retained image tag. There is no stable hostname: new releases receive new localhost ports, so this version does not provide seamless public traffic switching.

## API reference

Visit <http://127.0.0.1:8000/docs> (Swagger UI). Protected endpoints require the `X-MiniCloud-Token` header.

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/health` | Control plane / database health (not worker health) |
| GET | `/api/overview` | Dashboard counters |
| GET/POST | `/api/projects` | List/create projects |
| GET | `/api/projects/{id}` | Active release and recent release history |
| POST | `/api/projects/{id}/deploy` | Enqueue new build |
| POST | `/api/projects/{id}/rollback/{release_id}` | Reuse a successful image |
| GET | `/api/deployments/{id}` | Release status and logs |

Example:

```bash
TOKEN=$(python -m minicloud.cli token)
curl -H "X-MiniCloud-Token: $TOKEN" http://127.0.0.1:8000/api/projects
```

## Testing

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

The automated tests use a temporary SQLite database and a simulated Docker runner to exercise the real API, deployment state transitions, health-gated promotion, rollback, restart recovery, runtime status, validation and bounded subprocess execution. The Docker command construction is tested separately. These tests do **not** certify real Docker builds or PostgreSQL operation. Follow the quick-start steps on a real Docker host for an end-to-end smoke test. The browser test can also be run using `python -m pip install playwright` and `python -m playwright install chromium`, then `python scripts/browser_smoke.py`.

## Security and operational boundaries

**Only deploy your own or explicitly trusted repositories.** Building arbitrary Dockerfiles is code execution. Docker access is powerful; runtime memory/CPU/PID limits and dropped capabilities are not a complete security sandbox. Never expose this console publicly or use it for untrusted customers. The default API and published app ports are bound to localhost, with token authorization for control-plane operations. Keep your `.minicloud` directory private. The console stores build/runtime log tails and may retain secrets accidentally printed by your applications; there is no automated secret redaction. App images and running containers consume disk/memory, including retained images used for rollback. Builds are not separately quota-isolated. This is a single-worker design for macOS/Linux, not a horizontally scaled scheduler. Runtime state is periodically sampled, not a continuous HTTP health check. There is no persistent application data, TLS, private repository authentication, encrypted secret store, billing, user management, automatic scaling or managed DNS.

## Stopping and cleaning up

Ctrl+C stops the API and worker; it does **not** stop already running applications. To stop only this installation's containers, first stop the worker, then run:

```bash
python -m minicloud.cli token >/dev/null
INSTANCE=$(python -c 'import hashlib; from minicloud.config import load_settings; print("mc-"+hashlib.sha256(str(load_settings().state_dir).encode()).hexdigest()[:8])')
docker ps -a --filter "label=minicloud.instance=$INSTANCE"
```

Review the listed containers, then remove only the matching ones if desired:

```bash
docker ps -aq --filter "label=minicloud.instance=$INSTANCE" | while read -r id; do docker rm -f "$id"; done
```

Retained images are not removed automatically because they enable rollback. Inspect them using `docker images --filter "label=minicloud.instance=$INSTANCE"`. Remove only selected images you no longer need, using `docker image rm IMAGE_ID`. Restart the worker to refresh the console's runtime state. To stop the optional PostgreSQL container, use `docker compose stop postgres`. Do not delete the database or retained images unless you intend to reset the installation.

## Resume / next milestones

After running real Docker deployments and measuring the results, describe the actual work and metrics. For example: “Built a local PaaS control plane with FastAPI, Docker and a durable SQL job queue; implemented health-gated deployments, release rollback, token-authenticated APIs and automated lifecycle tests.” Do not claim a measured performance improvement or production-scale service without evidence.

Useful next steps: GitHub webhook integration with signed requests, a dedicated reverse proxy and isolated app domains, secret management, image retention and garbage collection, job cancellation, per-project environment configuration, stronger workload isolation, observability, and scaling beyond one worker.

### Verification of this delivered version

- Nine automated pytest tests passed in the build environment; JavaScript syntax validation passed.
- The browser smoke test is included, but could not be completed here because the browser's navigation policy blocked localhost access.
- Docker Engine and a PostgreSQL server were unavailable here. Real image builds, runtime networking and PostgreSQL remain to be verified on your machine.

## Public portfolio demo

The root Dockerfile serves a static, isolated interactive browser simulation on port 80 (suitable for Railway). Visitors can create sample projects, simulate healthy and failed releases, view illustrative logs and roll back. No repositories are fetched or executed; no container worker, credentials or database are exposed. Refreshing the page resets the demo. The original local FastAPI/Docker runtime is unchanged and follows the quick start above. Run the demo model test with `node public_demo/test-engine.js`.

## v0.2: Real Railway deployments (bring your own project)

Open the live console at https://minicloud-demo-production.up.railway.app/live/ (the original simulation is still available at the root URL).

1. Sign in to your own Railway account and create a dedicated empty project with one environment. Link GitHub and grant Railway access to the desired repository.
2. In project settings, generate a project token scoped to that environment. Do not use an account or workspace token. Enter the project token only in the live console. The console sends it over HTTPS to the gateway, which forwards only fixed GraphQL operations to Railway. It is held in tab memory, not persisted to disk, browser storage or a database. Disconnect and revoke the token in Railway when finished. OAuth is not yet configured.
3. Connect the project, choose New service, enter a GitHub owner/repo or repository URL and explicitly confirm the use of your own Railway resources. Railway builds the repository's default branch using its build settings. Review deployment history and provider logs; refresh to check progress. Generate a Railway domain for a public HTTP application, and redeploy or roll back eligible historical releases.

MiniCloud does not provision workloads in the platform owner's account, does not use a host Railway credential, never upgrades paid plans, and never executes visitor repository code itself. Railway bills each visitor's own account according to its plan and usage. Free credits and free plans have limits; disconnecting does not stop existing services. Manage/stop them in Railway. The MiniCloud gateway itself runs on the owner's existing free/trial hosting allowance and may become unavailable when that allowance runs out.

The root Dockerfile runs the unprivileged FastAPI public gateway on port 8080 and serves the original simulation plus the real console. The existing local Docker worker remains separate. To test the gateway locally, install `live_console/requirements.txt` and run `python -m unittest live_console.test_gateway`; the tests use a mocked provider, not live credentials or paid resources. The gateway derives the project/environment from each token, checks service/deployment membership, restricts writes to explicit actions, uses bounded inputs/responses and rate limits, and never retries mutations automatically. Full live end-to-end deployment requires a visitor's own authorized project token; provider permissions and repository access may still reject an operation.

API reference: https://docs.railway.com/integrations/api and https://docs.railway.com/integrations/api/api-cookbook
