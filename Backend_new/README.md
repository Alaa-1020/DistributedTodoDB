# Todo API (Backend) - Member 3

REST API for the Distributed Database Systems project (Fall 2026), built with
**FastAPI + psycopg3** on a 3-node **CockroachDB v23.1** cluster.

## Files

| File | Purpose |
|---|---|
| `main.py` | Endpoints, validation models, error handling |
| `db.py` | Connection to the cluster (`get_conn`) and the transaction wrapper (`run_in_tx`) |
| `requirements.txt` | Python dependencies |

## Run

```bash
pip install -r requirements.txt
uvicorn main:app --reload
```

Make sure the cluster is up (`start-cluster.ps1`) and `schema.sql` was applied.
Then open **http://localhost:8000/docs** (Swagger UI) to try every endpoint.

Optional environment variables: `CRDB_HOST` (default `localhost`),
`CRDB_PORTS` (default `26257,26258,26259`), `CRDB_DB` (default `todo_app`).

## Endpoints

| Method | Path | Description | Success |
|---|---|---|---|
| GET | `/health` | Returns the `node_id` of the node that served the request | 200 |
| POST | `/users` | Create a user `{username, email}` | 201 |
| GET | `/users/{user_id}` | Get a user | 200 |
| POST | `/users/{user_id}/todos` | Create a todo (optional `Idempotency-Key` header) | 201 |
| GET | `/users/{user_id}/todos?status=&limit=&offset=` | List todos, newest first, filter by status | 200 |
| GET | `/users/{user_id}/todos/{todo_id}` | Get one todo | 200 |
| PUT | `/users/{user_id}/todos/{todo_id}` | Update (body must include the current `version`) | 200 |
| DELETE | `/users/{user_id}/todos/{todo_id}` | Delete a todo | 204 |

### Request bodies

Create todo:
```json
{"title": "Write report", "description": "optional", "status": "pending", "priority": 2, "due_date": "2026-12-20T10:00:00Z"}
```
`status`: `pending | in_progress | completed`, `priority`: 1 (high) to 3 (low).

Update todo (all fields optional except `version`):
```json
{"version": 1, "status": "completed"}
```

### Examples

```bash
curl -X POST localhost:8000/users -H "Content-Type: application/json" \
     -d '{"username":"rewan","email":"rewan@example.com"}'

curl -X POST localhost:8000/users/<USER_ID>/todos -H "Content-Type: application/json" \
     -d '{"title":"Test the API"}'

curl "localhost:8000/users/<USER_ID>/todos?status=pending&limit=10"
```

## Error codes

| Code | Meaning |
|---|---|
| 404 | User or todo not found |
| 409 | Duplicate username/email, or version mismatch on update (todo changed by someone else) |
| 422 | Validation error (empty title, priority outside 1-3, bad status, bad email...) |
| 503 | Database unavailable or transaction failed; safe to retry (`Retry-After: 1`) |

## Design notes

- **Optimistic concurrency:** `PUT` does `UPDATE ... WHERE id = ? AND version = ?` and
  increments `version` and `updated_at`. Zero rows updated means 404 (todo does not
  exist) or 409 (version mismatch).
- **Distributed connections:** `get_conn()` shuffles the node list on every new
  connection. This spreads the load across all nodes, and if a node is down the
  driver automatically tries the next host (connection failover).
- **Single transaction entry point:** every endpoint runs its database work through
  `run_in_tx(fn)` in `db.py`. `fn` only touches the database and never raises HTTP
  errors, so the whole function can be re-run safely. This is where the retry on
  serialization failures (SQLSTATE 40001) and the idempotency check are added
  by Member 4, without changing the endpoints.
- **CORS** is enabled so a frontend can be added later.

## Integration points

- **Member 4:** retry loop inside `run_in_tx`; idempotency handling in `create_todo`
  (the `Idempotency-Key` header is already accepted).
- **Member 5:** failover behaviour of `get_conn()`.
- **Member 6:** load test targets the endpoints above; `/health` shows which node
  handled each request.
