# FlowForge runbook

Except where noted, the commands below were run from this repository on Windows PowerShell with Python 3.13, Node 22, and Docker 29. Host ports in `docker-compose.yml` are 18080, 8001, 5433, and 6380 because 8080, 8000, 5432, and 6379 were already taken on that machine.

## Prerequisites

- Python 3.12 or newer
- Node.js 22
- Docker with Compose v2

Check:

```powershell
python --version
node --version
docker --version
```

## Installation

From the repository root.

Backend:

```powershell
cd backend
python -m pip install -r requirements.txt
```

Frontend:

```powershell
cd frontend
npm install
```

## Environment setup

The Compose file already sets the backend environment. You do not need a `.env` file for `docker compose up`.

For a local API process, copy the example and leave it in `backend/.env`:

```powershell
copy .env.example backend\.env
```

Values:

```
DATABASE_URL=postgresql+psycopg://flowforge:flowforge@localhost:5433/flowforge
REDIS_URL=redis://localhost:6380/0
APP_ENV=development
JWT_SECRET=dev-only-change-me
JWT_EXPIRE_MINUTES=1440
CORS_ORIGINS=http://localhost:5173,http://localhost:18080
SYNC_EXECUTION=0
```

`JWT_SECRET` and the database password are development defaults. Change both before any shared deployment.

`SYNC_EXECUTION=1` makes the API wait for the execution thread. Pytest sets this itself. Leave it at `0` for Docker.

## Local development

Start only Postgres and Redis:

```powershell
docker compose up -d postgres redis
```

API, from `backend/` with `backend/.env` present:

```powershell
uvicorn app.main:app --reload --port 8000
```

UI, from `frontend/`. The Vite proxy targets port 8000, which matches the command above:

```powershell
npm run dev
```

Open `http://localhost:5173`.

## Docker commands

From the repository root:

```powershell
docker compose up --build -d
docker compose ps
```

Verified result after that command:

| Container | Host port |
| --- | --- |
| flowforge-frontend-1 | 18080 |
| flowforge-backend-1 | 8001 |
| flowforge-postgres-1 | 5433 |
| flowforge-redis-1 | 6380 |

Health:

```powershell
Invoke-RestMethod http://localhost:8001/health
```

Expected body: `status`, `database`, and `redis` all `ok`.

UI: `http://localhost:18080`

API docs: `http://localhost:8001/docs`

Logs:

```powershell
docker compose logs backend --tail 50
docker compose logs frontend --tail 20
```

## Testing commands

From `backend/`:

```powershell
python -m pytest
```

Verified: 129 tests passed.

```
tests/test_auth.py: 15
tests/test_body_limit.py: 4
tests/test_config.py: 5
tests/test_edge_order.py: 2
tests/test_engine.py: 31
tests/test_executions.py: 16
tests/test_failure_recording.py: 5
tests/test_http_node.py: 20
tests/test_unstorable_input.py: 11
tests/test_workflows.py: 17
```

The suite uses a temporary SQLite database and fakeredis. It does not touch the Compose Postgres volume.

To run the same tests on PostgreSQL, start a separate throwaway server, from `backend/`:

```powershell
docker run -d --rm --name flowforge-test-db -e POSTGRES_USER=flowforge -e POSTGRES_PASSWORD=flowforge -e POSTGRES_DB=flowforge_test -p 127.0.0.1:55432:5432 postgres:16-alpine
do { Start-Sleep 1; docker exec flowforge-test-db pg_isready -q -h localhost -U flowforge } until ($LASTEXITCODE -eq 0)
$env:TEST_DATABASE_URL = "postgresql+psycopg://flowforge:flowforge@127.0.0.1:55432/flowforge_test"
python -m pytest
Remove-Item Env:TEST_DATABASE_URL
docker stop flowforge-test-db
```

Every test drops all tables, so the suite refuses a database whose name does not end in `_test`.

Frontend tests and build, from `frontend/`:

```powershell
npm test
npm run build
```

Verified: Vite wrote `frontend/dist`.

## API examples

These calls were executed against `http://localhost:8001` by `backend/scripts/verify_stack.py`:

```powershell
cd backend
python scripts\verify_stack.py
```

Verified output included:

```
register 201
save 200 6
execute 202 pending
detail success {'status': 'paid', 'total': 42, 'tier': 'priority'}
steps ['Webhook', 'Paid?', 'Map fields', 'Store', 'Accepted']
history 200 1 success
failure failed URL resolves to a blocked address
frontend proxy 200
```

Equivalent manual calls:

```powershell
$base = "http://localhost:8001"
$auth = Invoke-RestMethod -Method Post -Uri "$base/auth/register" -ContentType "application/json" -Body '{"email":"ada@example.com","password":"password123"}'
$token = $auth.access_token
$headers = @{ Authorization = "Bearer $token" }
Invoke-RestMethod -Method Post -Uri "$base/workflows" -Headers $headers -ContentType "application/json" -Body '{"name":"Orders","description":"Demo"}'
```

The register call returns 409 if that email already exists. Log in instead:

```powershell
Invoke-RestMethod -Method Post -Uri "$base/auth/login" -ContentType "application/json" -Body '{"email":"ada@example.com","password":"password123"}'
```

Webhook, after you have a workflow id and its `webhook_secret` from `GET /workflows/{id}`:

```powershell
Invoke-RestMethod -Method Post -Uri "$base/webhooks/WORKFLOW_ID" -Headers @{ "X-Webhook-Token" = "SECRET" } -ContentType "application/json" -Body '{"input":{"status":"paid","amount":9,"email":"a@b.com"}}'
```

Redis keys written by a run:

```powershell
docker compose exec redis redis-cli keys "*"
```

Verified keys look like `workflow:<id>` and `execution:<id>`.

## Debugging

- `GET /health` shows whether Postgres or Redis is the dependency that failed. Postgres down returns HTTP 503.
- Execution detail keeps the node error string. A blocked URL, HTTP timeout, or bad condition shows up there and on the workflow execution row.
- `docker compose logs backend` prints `Execution <id> failed: ...` for expected node errors.
- If the UI says it cannot reach the API, confirm the frontend container is up and open `http://localhost:18080/api/health`. Nginx strips `/api` and proxies to the backend container.
- A run that failed with `The server stopped before this run finished` was cut off by a backend stop. Startup marks it, and logs `Marked N interrupted run(s) as failed`. Check which steps already ran before you run the workflow again.
- Do not start a second backend on the same database, such as a local uvicorn next to the Compose one. Its startup marks the other backend's active runs as failed.
- Pytest from the repository root is the wrong directory. Run it from `backend/` so Python imports this project's `app` package.

## Shutdown and cleanup

```powershell
docker compose down
```

Remove the database volume as well:

```powershell
docker compose down -v
```

## Deployment

Nothing in this repository deploys to a cloud account. `docker compose up --build` is the supported way to run it. There is no Kubernetes or Terraform. `.github/workflows/ci.yml` runs the tests and builds on every push and pull request, but it does not deploy.

Before any machine other than your own:

- replace `JWT_SECRET` and set `APP_ENV=production`. The API then refuses to start with the example secret.
- replace `POSTGRES_PASSWORD` and `DATABASE_URL`
- do not put production credentials in HTTP node headers

## Project structure

```
docker-compose.yml
.env.example
README.md
RUNBOOK.md
LICENSE
docs/
backend/
  Dockerfile
  requirements.txt
  pytest.ini
  app/main.py
  app/models.py
  app/routers/
  app/engine/executor.py
  app/engine/nodes.py
  app/engine/validate.py
  scripts/verify_stack.py
  tests/
frontend/
  Dockerfile
  nginx.conf
  src/pages/Editor.jsx
  src/pages/Dashboard.jsx
  src/pages/ExecutionDetail.jsx
```
