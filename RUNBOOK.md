# FlowForge runbook

Commands below were run from this repository on Windows PowerShell with Python 3.13, Node 22, and Docker 29. Host ports in `docker-compose.yml` are 18080, 8001, 5433, and 6380 because 8080, 8000, 5432, and 6379 were already taken on that machine.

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

Port 8000 was already in use while this runbook was checked, so that process was not started. The API that was checked is the Compose backend on port 8001.

UI, from `frontend/`. The Vite proxy targets port 8000, which matches the command above:

```powershell
npm run dev
```

Open `http://localhost:5173`. The browser pass used the Docker frontend at `http://localhost:18080` instead of the Vite dev server.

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

Verified: 83 tests passed.

```
tests/test_auth.py: 13
tests/test_engine.py: 27
tests/test_executions.py: 15
tests/test_http_node.py: 13
tests/test_workflows.py: 15
```

The suite uses a temporary SQLite database and fakeredis. It does not touch the Compose Postgres volume.

Frontend build, from `frontend/`:

```powershell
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
- A run stuck on `running` means the backend process stopped mid-walk. Start the backend again and run the workflow again. This project does not resume a dead thread.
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

Nothing in this repository deploys to a cloud account. `docker compose up --build` is the supported way to run it. There is no Kubernetes, Terraform, or CI workflow.

Before any machine other than your own:

- replace `JWT_SECRET`
- replace `POSTGRES_PASSWORD` and `DATABASE_URL`
- do not put production credentials in HTTP node headers

## Project structure

```
docker-compose.yml
.env.example
README.md
RUNBOOK.md
PROJECT_STATUS.md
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

## Five-minute interview demo

1. Open `http://localhost:18080` and register.
2. Create a workflow named `Paid orders`.
3. Click **Load example**. The graph is Webhook → Condition → Transform → Save Data → Response, with a false branch to Rejected.
4. Click the Condition node and show `status equals paid`.
5. Click **Run** and keep the default JSON. The detail page should show `success` and output `{"status":"paid","total":42,"tier":"priority"}`.
6. Open **All runs** to show the history row.
7. Say how the walk works: one Webhook, condition chooses one handle, each node is a row in `node_executions`, Postgres is the record, Redis only caches the graph and the current step.
8. For failure, add an HTTP Request node aimed at `http://127.0.0.1/secret` and run it. The execution is `failed` and the error is `URL resolves to a blocked address`. The Response node after it does not run.

This browser path was verified: register, create, load example, save, run, and read the success timeline.
