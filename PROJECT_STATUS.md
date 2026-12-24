# Project status

Checked on 24 September 2026 on Windows, Python 3.13, Node 22, Docker 29.

## What works

- Register, login, and JWT-protected workflow CRUD. Another user's workflow returns 404.
- Graph save and a deterministic walk: Webhook, Condition branches, Transform, Delay, Save Data, Response.
- HTTP node with timeout, method allow-list, 1 MB response cap, no redirects, and blocks for localhost, private addresses, and metadata IPs.
- Failed nodes stop the walk and keep the error on the execution.
- Execution history and execution detail.
- Redis graph cache and per-run execution state. PostgreSQL remains the source of truth.
- React editor: add nodes, load the example graph, configure a condition, save, run, and open the result.
- `docker compose up --build -d` builds and starts frontend, backend, PostgreSQL, and Redis.

## What was run

- `python -m pytest` from `backend/`: 83 passed.
- `npm run build` from `frontend/`: Vite build succeeded.
- `docker compose up --build -d`: all four containers up.
- `Invoke-RestMethod http://localhost:8001/health`: `status`, `database`, and `redis` were `ok`.
- `python scripts/verify_stack.py`: sample workflow returned `{"status":"paid","total":42,"tier":"priority"}`. An HTTP node to `127.0.0.1` failed with `URL resolves to a blocked address`. The frontend proxy `http://localhost:18080/api/health` returned 200.
- Browser at `http://localhost:18080`: register, create a workflow, load example, save, run, and read a success timeline for the same paid-order output.
- `docker compose exec redis redis-cli keys "*"` showed `execution:<id>` keys after those runs. Workflow cache keys expire after 60 seconds.

## Rechecked on 24 December 2026

After a round of fixes, on Python 3.13 (tests) and the Python 3.12 image (Compose):

- Backend suite: 126 passed, with each test file run as its own process.
- Compose stack with PostgreSQL and Redis: `scripts/verify_stack.py` passed.
- A PostgreSQL database without `workflow_edges.sort_order` gained the column on restart.

The browser flow was run before these fixes and not repeated after them. The frontend code did not change.

## What was not run

- `uvicorn` on port 8000. That port was already taken.
- `npm run dev`. The checked UI was the nginx image, not the Vite dev server.
- No cloud deploy. This repo has no deployment target.

## Host ports

Compose publishes frontend `18080`, backend `8001`, Postgres `5433`, and Redis `6380`. The defaults 8080, 8000, 5432, and 6379 were already allocated on the verification machine. Inside the Docker network the backend still uses `postgres:5432` and `redis:6379`.

## Secrets check

No real credentials are committed. `.env` is gitignored. `.env.example` and Compose use the local values `flowforge` / `dev-only-change-me`. Webhook tokens are random per workflow and stored so the editor can show them. Do not put production API keys in HTTP node headers.
