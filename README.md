# FlowForge

FlowForge is a small visual workflow runner. You draw a graph of nodes, FlowForge walks that graph in order, and it stores every run.

It is a portfolio project for talking about workflow engines, HTTP APIs, PostgreSQL, Redis, and a React editor. It is intentionally one backend process and one frontend, not a production automation platform.

## Why FlowForge exists

The interesting part of a workflow tool is the execution model: a graph, a start node, data passed from node to node, a branch, and a record of what happened when something failed.

FlowForge keeps that path easy to trace in an interview.

- The editor is a React Flow canvas.
- FastAPI owns authentication, the workflow API, and the webhook.
- A single Python module walks the graph.
- PostgreSQL stores the graph and the run history.
- Redis caches the graph for a short time and records which node is currently running.

## Architecture

```mermaid
flowchart LR
    Browser["React editor"] --> API["FastAPI"]
    API --> Engine["Workflow engine"]
    Engine --> Postgres["PostgreSQL"]
    Engine --> Redis["Redis"]
    API --> Postgres
    Webhook["POST /webhooks/{id}"] --> API
```

```mermaid
sequenceDiagram
    participant UI as React
    participant API as FastAPI
    participant Worker as Execution thread
    participant DB as PostgreSQL
    participant Cache as Redis

    UI->>API: POST /workflows/{id}/execute
    API->>DB: insert execution as pending
    API-->>UI: 202 Accepted
    API->>Worker: start thread
    Worker->>Cache: read workflow cache
    Worker->>DB: load graph on cache miss
    loop each node
        Worker->>DB: insert node_executions row
        Worker->>Cache: write current step
    end
    Worker->>DB: mark success or failed
    UI->>API: GET /executions/{id}
    API->>DB: read the run
```

One FastAPI process serves the API. Each execution starts a daemon thread. The thread opens its own database session, so the HTTP request can return before the run finishes. Tests set `SYNC_EXECUTION=1` and join that thread so assertions stay deterministic.

## Workflow execution model

1. Load the workflow graph. Redis is checked first. PostgreSQL is the source of truth.
2. Validate the graph.
3. Start at the single Webhook node.
4. Execute that node and pass its output to the next node.
5. A Condition node follows only the `true` or `false` edge.
6. Every other node follows its outgoing edges in saved order.
7. Each node runs at most once.
8. Write a `node_executions` row for every node that ran, including failures.
9. Mark the workflow execution `success` or `failed`.
10. Return the output of the Response node, or the output of the last leaf if the graph has no Response.

Graphs are limited to 50 nodes and 100 edges. Each node runs at most once, so a run has at most 50 steps. The engine's own ceiling of 100 steps is only a backstop. There is no user-supplied Python execution.

A saved draft can be incomplete. A cycle or a missing Webhook is recorded as a failed execution when you run it. Self-loops, duplicate connections, and connections to unknown nodes are rejected on save.

## Node types

| Node | What it does with the current JSON object |
| --- | --- |
| Webhook | Receives the execution input and passes it on. |
| HTTP Request | Sends GET, POST, PUT, PATCH, or DELETE. `{{field}}` reads a value from the current object. A non-2xx response fails the run. |
| Condition | Compares one field. Operators: equals, not equals, contains, greater than, less than. |
| Transform | Renames fields, sets fields, and removes fields. Set values can use `{{field}}`. |
| Delay | Waits up to 5 seconds, then passes the object through. |
| Save Data | Inserts the object into `saved_records` and passes it on. |
| Response | Terminal node. Its input becomes the workflow result. |

## Database model

```mermaid
erDiagram
    users ||--o{ workflows : owns
    workflows ||--o{ workflow_nodes : contains
    workflows ||--o{ workflow_edges : contains
    workflows ||--o{ workflow_executions : runs
    workflow_executions ||--o{ node_executions : records
    workflows ||--o{ saved_records : stores
    users {
        string id
        string email
        string password_hash
    }
    workflows {
        string id
        string name
        string webhook_secret
    }
    workflow_nodes {
        string id
        string type
        json config
    }
    workflow_edges {
        string source_node_id
        string target_node_id
        string source_handle
        int sort_order
    }
    workflow_executions {
        string status
        json input_data
        json output_data
        string error
    }
    node_executions {
        int step_index
        string status
        json output_data
        string error
    }
    saved_records {
        json data
    }
```

`node_executions.node_id` is a snapshot string, not a foreign key, so history still makes sense after the graph is edited.

Indexes cover user and workflow lookups, edge sources, and executions by workflow and start time. The history query sorts by `created_at`, so that last index helps it filter by workflow but not sort. Foreign keys use `ON DELETE CASCADE`. Tables are created with SQLAlchemy `create_all` on startup. There is no migration tool. Startup also adds `workflow_edges.sort_order` to a database created before that column existed.

## API endpoints

| Method | Path | Auth | Purpose |
| --- | --- | --- | --- |
| GET | `/health` | No | Database and Redis status |
| POST | `/auth/register` | No | Create a user and return a JWT |
| POST | `/auth/login` | No | Return a JWT |
| GET | `/auth/me` | JWT | Current user |
| POST | `/workflows` | JWT | Create an empty workflow |
| GET | `/workflows` | JWT | List the caller's workflows |
| GET | `/workflows/{id}` | JWT | Graph, including the webhook token |
| PUT | `/workflows/{id}` | JWT | Rename and replace the graph |
| DELETE | `/workflows/{id}` | JWT | Delete the workflow and its runs |
| POST | `/workflows/{id}/execute` | JWT | Start a run. Returns 202 |
| GET | `/workflows/{id}/executions` | JWT | Recent runs |
| GET | `/executions/{id}` | JWT | One run, including node rows |
| POST | `/webhooks/{id}` | `X-Webhook-Token` | Start a run from outside |

Interactive docs are at `http://localhost:8001/docs` when the stack is running with the ports in `docker-compose.yml`.

Another user's workflow returns 404, so the API does not reveal that the id exists. The webhook returns the same 401 for an unknown id and a wrong token.

## Screens

The Docker frontend is served at `http://localhost:18080`.

- **Register and login.** Email and password. The password hash never leaves the API.
- **Dashboard.** Create, open, and delete workflows you own.
- **Editor.** Node palette on the left, React Flow canvas in the center, configuration on the right. Save and Run sit in the top bar. Load example builds the paid-order graph below.
- **History and execution detail.** Status, input, output, and one row per node that ran. A failed node keeps its error text.

These screens were exercised in a browser against the Compose stack: register, create a workflow, load the example, save, run, and read the success page.

## Installation

Prerequisites: Python 3.12+, Node 22+, and Docker.

Backend tests do not need Docker. From `backend/`:

```bash
python -m pip install -r requirements.txt
python -m pytest
```

That suite was run with Python 3.13 on Windows. It uses a temporary SQLite file and fakeredis.

Frontend production build, from `frontend/`:

```bash
npm install
npm run build
```

Local UI development proxies `/api` to `http://localhost:8000`. If you run the API from Compose, that host port is `8001`, so either run Uvicorn yourself on port 8000 or change the proxy target in `frontend/vite.config.js`.

```bash
cd backend
uvicorn app.main:app --reload --port 8000
```

Copy `.env.example` to `backend/.env` first. The example points at the Compose host ports.

## Docker

From the repository root:

```bash
docker compose up --build -d
```

Published ports in this repo:

| Service | Host | Container |
| --- | --- | --- |
| Frontend | 18080 | 80 |
| Backend | 8001 | 8000 |
| PostgreSQL | 5433 | 5432 |
| Redis | 6380 | 6379 |

The host ports avoid the common defaults because those were already in use on the machine where this project was verified. Inside the Compose network the backend still talks to `postgres:5432` and `redis:6379`.

```powershell
docker compose ps
Invoke-RestMethod http://localhost:8001/health
```

`/health` returns `ok` only when both PostgreSQL and Redis answer. If Postgres is down the status code is 503.

Stop the stack:

```bash
docker compose down
```

`docker compose down -v` also deletes the Postgres volume.

The Compose `JWT_SECRET` and database password are local defaults from `.env.example`. Change them before using this anywhere other than your machine. The API refuses to start with the example `JWT_SECRET` unless `APP_ENV=development`, which Compose and `.env.example` set for local use.

## Testing

`python -m pytest` from `backend/` collects 126 tests:

- registration, login, JWT rejection, expired tokens
- workflow create, read, update, delete
- ownership checks that return 404
- graph rules: one Webhook, no cycles, condition handles, no edges out of Response
- condition branches for every operator
- transform rename, set, template, and remove
- delay limits
- Save Data persistence
- HTTP success, POST body, non-2xx, timeout, response size, redirects
- SSRF guards for localhost, loopback, private IPs, link-local metadata, and `file://`
- failed node stops the rest of the graph, and unexpected errors still close the run and node rows
- execution history and webhook token checks
- request size limits, input the database cannot store, and the JWT secret check
- saved edge order, and adding its column to an existing database
- Redis graph cache invalidation and execution state

The tests run against SQLite with foreign keys and WAL enabled. The Compose verification below ran against PostgreSQL and Redis.

## Example workflow

Webhook → Condition (`status` equals `paid`)

- true → Transform → Save Data → Response `Accepted`
- false → Response `Rejected`

Input:

```json
{"status": "paid", "amount": 42, "email": "ada@example.com"}
```

Transform renames `amount` to `total`, sets `tier` to `priority`, and removes `email`.

Output:

```json
{"status": "paid", "total": 42, "tier": "priority"}
```

The same graph is what **Load example** builds in the editor. `backend/scripts/verify_stack.py` creates it through the API, runs it, and also runs an HTTP node pointed at `127.0.0.1`, which fails with `URL resolves to a blocked address`.

## Security considerations

- Passwords are hashed with bcrypt and limited to 72 bytes, the most bcrypt reads. API responses do not include the hash.
- JWTs are HS256. The decoder accepts only that algorithm.
- Workflow and execution reads check `user_id`. A miss is a 404.
- Webhook calls must send `X-Webhook-Token`. Comparison uses `secrets.compare_digest`.
- Request bodies are JSON objects. Every body is capped at 256 KB, and a larger one returns 413.
- The HTTP node allows only `http` and `https`, blocks localhost and private, shared (100.64.0.0/10), link-local, reserved, and multicast addresses, ignores proxy environment variables, resolves DNS before the request, refuses credentials in the URL, does not follow redirects, limits the whole request after the DNS lookup to at most 10 seconds, and stops reading after 1 MB.
- Headers named `Host`, `Content-Length`, `Transfer-Encoding`, and `Connection` are dropped.
- Node configuration is stored in PostgreSQL. Do not put real API keys in HTTP headers. This project has no secrets vault.
- There is no endpoint that evaluates Python, JavaScript, or shell supplied by the user.

## Design decisions

- One process, not microservices. The thread-per-run model is enough to show that the request returns before the walk finishes.
- Celery is not used. The worker is a daemon thread and a function you can read in `app/engine/executor.py`.
- Redis is not on the read path for the editor. The editor reads PostgreSQL. The engine caches the graph for 60 seconds and deletes that key on save or delete. Each entry also stores the workflow's `updated_at`, and a run ignores an entry that does not match PostgreSQL.
- Graph validation runs at execution time, so a half-built canvas can still be saved.
- `saved_records` exists because Save Data needs a table of its own. The other execution tables already store every node's output.
- Tests use SQLite so `pytest` does not require Docker. The SQL stays portable: string ids, JSON, and standard foreign keys.

## Limitations

- One thread per run, with no retry and no recovery if the process dies mid-run. A row can remain `running`.
- Joins are not merged. If two edges reach the same node, the first visit wins and the node does not run again.
- The SSRF guard checks the resolved address immediately before the request. It does not pin the connection to that IP, so a DNS rebinding race is still theoretically possible. Redirects are disabled, which closes the common redirect-to-metadata case.
- Webhook tokens are stored in plaintext so the editor can show them again.
- No Alembic migrations, rate limits, or refresh tokens.
- The HTTP node is a basic client. It will not call arbitrary internal services on purpose, and it is not a general outbound proxy.

## Future improvements

- A single worker loop pulling execution ids from a Redis list, instead of one thread per run.
- Alembic migrations.
- A hashed webhook token that is shown only once.
- IP pinning for HTTP requests after the DNS check.
- A stronger join model if a later node must wait for more than one parent.

## Project layout

```
backend/app/main.py                 API entrypoint
backend/app/models.py               tables
backend/app/engine/executor.py      graph walk
backend/app/engine/nodes.py         node behavior and HTTP guard
backend/app/engine/validate.py      graph rules
backend/tests                       pytest suite
frontend/src/pages/Editor.jsx       React Flow editor
docker-compose.yml                  frontend, backend, Postgres, Redis
RUNBOOK.md                          commands and a five-minute demo
```
