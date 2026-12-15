# Distributed Todo List API

Final project for Distributed Database Systems (Fall 2026).
A REST API built with **FastAPI + psycopg3** on a 3-node **CockroachDB v23.1** cluster.

## Architecture

```mermaid
flowchart TD
    C[Client / Swagger / test scripts] --> A[FastAPI - main.py]
    A --> D[db.py - retry and failover]
    D --> N1[(node1 :26257)]
    D --> N2[(node2 :26258)]
    D --> N3[(node3 :26259)]
```

## Distributed features

| Feature | How it works |
|---|---|
| No insert hotspots | UUID primary keys; hash-sharded index on `idempotency_keys.expires_at` |
| Serialization retry | SQLSTATE `40001` is retried with exponential backoff and jitter |
| Idempotent sends | `Idempotency-Key` header: a repeated request returns the stored response |
| Connection failover | Node order is shuffled on each connection; unreachable nodes are skipped |
| Concurrent updates | `version` column (optimistic concurrency): stale updates get `409` |

## Project structure

| Folder | Contents |
|---|---|
| `Backend_new/` | API, tests and load test |
| `DB/` | `schema.sql`, `seed.sql`, `verify.sql` |
| `scripts/` | PowerShell scripts to run the cluster |
| `docs/` | ERD, requirements and schema design |

## Setup (Windows, PowerShell)

Requirements: Python 3 and CockroachDB v23.1.
Run the commands from the repository root.

### 1. Set your paths

```powershell
$env:COCKROACH_EXE = "C:\path\to\cockroach.exe"
$env:CRDB_ROOT = "C:\path\to\cluster-data"
Set-ExecutionPolicy -Scope Process Bypass
```

These apply to the current window only. Defaults are in `scripts\config.ps1`.

### 2. Start the cluster

```powershell
.\scripts\start-cluster.ps1
.\scripts\initialize-cluster.ps1   # first time only
```

### 3. Create the database (first time only)

```powershell
& $env:COCKROACH_EXE sql --insecure --host=localhost:26257 -f DB\schema.sql
& $env:COCKROACH_EXE sql --insecure --host=localhost:26257 -f DB\seed.sql
```

### 4. Run the API

```powershell
cd Backend_new
pip install -r requirements.txt
uvicorn main:app --reload
```

- API docs: http://localhost:8000/docs
- CockroachDB console: http://localhost:8080

Endpoint details are in [Backend_new/README.md](Backend_new/README.md).

## Tests

Keep the API running and open a second window in `Backend_new`.

```powershell
pip install httpx
python test_reliability.py
python load_test.py --workers 16 --creates 200 --output load_results.json
python failover_test.py
```

While `failover_test.py` is running, stop a node from a third window
(repository root, after step 1):

```powershell
.\scripts\stop-node.ps1 -Node 2
.\scripts\restart-node2.ps1
```

Stop the whole cluster with `.\scripts\stop-cluster.ps1`.

## Load test results

From [load_w16_final.json](Backend_new/load_w16_final.json), 16 workers:

| Scenario | Requests | Result | p95 latency |
|---|---|---|---|
| Unique inserts | 200 | all `201`, about 244 req/s | 75 ms |
| Same idempotency key | 20 | all `201`, one todo created | 227 ms |
| Same todo updated at once | 16 | one `200`, fifteen `409` | 171 ms |

`/health` requests by node: node 1 = 26, node 2 = 31, node 3 = 33.

## Documentation

- [ERD](docs/ERD.md)
- [Schema design](docs/SCHEMA_DESIGN.md)
- [Requirements](docs/REQUIREMENTS.md)
