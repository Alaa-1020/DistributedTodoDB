# Phase 1: Database Design & Schema Documentation

**Project:** Distributed Database Systems — Simple Todo List REST API  
**Target DBMS:** CockroachDB v23.1 (2–4 Node Cluster)  
**Deliverable Owner:** Person 1 (Database Design and Schema)  

---

## 1. Overview & Goals

This schema models a multi-user **Todo List REST API** designed specifically for **CockroachDB v23.1**. Beyond basic CRUD storage, the schema explicitly addresses distributed database challenges required by later project phases:

1. **Even Data Distribution (No Write Hotspots):** Avoids sequential primary keys so concurrent inserts spread across all cluster nodes.
2. **Low-Latency Distributed Reads:** Uses composite and covering (`STORING`) indexes to minimize cross-node network round-trips.
3. **Transaction Safety & Idempotency:** Provides an `idempotency_keys` table and a row `version` column to support `40001` serialization retries, idempotent writes, and optimistic concurrency control.

---

## 2. Tables & Data Types

### 2.1 `users`
Stores registered users who own todo items.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PRIMARY KEY DEFAULT gen_random_uuid()` | Randomly distributed unique user ID. |
| `username` | `STRING(50)` | `NOT NULL`, `UNIQUE`, non-empty `CHECK` | Public username. |
| `email` | `STRING(255)` | `NOT NULL`, `UNIQUE`, non-empty `CHECK` | User email address. |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | UTC timestamp of account creation. |

### 2.2 `todos`
Stores todo tasks owned by users.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PRIMARY KEY DEFAULT gen_random_uuid()` | Randomly distributed unique todo ID. |
| `user_id` | `UUID` | `NOT NULL REFERENCES users(id) ON DELETE CASCADE` | Owner user ID. |
| `title` | `STRING(255)` | `NOT NULL`, non-empty `CHECK` | Short task title. |
| `description` | `STRING` | Nullable | Detailed task notes. |
| `status` | `STRING(20)` | `NOT NULL DEFAULT 'pending'`, `CHECK IN ('pending', 'in_progress', 'completed')` | Workflow state. |
| `priority` | `INT2` | `NOT NULL DEFAULT 2`, `CHECK BETWEEN 1 AND 3` | Priority level (`1` = High, `2` = Medium, `3` = Low). |
| `due_date` | `TIMESTAMPTZ` | Nullable | Optional deadline. |
| `version` | `INT4` | `NOT NULL DEFAULT 1`, `CHECK >= 1` | Incremented on every update for optimistic concurrency checks. |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | Creation timestamp. |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | Last modification timestamp (updated by backend on writes). |

### 2.3 `idempotency_keys`
Prevents duplicate operations when clients or backend transactions retry after serialization errors (`40001`) or connection failovers.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `user_id` | `UUID` | `NOT NULL REFERENCES users(id) ON DELETE CASCADE` | Scopes keys per user (part 1 of PK). |
| `idempotency_key` | `STRING(255)` | `NOT NULL`, non-empty `CHECK` | Client-supplied `Idempotency-Key` header (part 2 of PK). |
| `request_method` | `STRING(10)` | `NOT NULL`, non-empty `CHECK` | HTTP method (e.g., `POST`). |
| `request_path` | `STRING(255)` | `NOT NULL` | Endpoint path (e.g., `/api/v1/todos`). |
| `request_hash` | `STRING(64)` | `NOT NULL` | SHA-256 hash of request payload to detect conflicting reuse of the same key. |
| `response_status` | `INT2` | `NOT NULL`, `CHECK BETWEEN 100 AND 599` | Cached HTTP status code to replay on retry. |
| `response_body` | `JSONB` | `NOT NULL` | Cached JSON response body to replay on retry. |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | When the key was first recorded. |
| `expires_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT (now() + INTERVAL '24 hours')` | Expiration timestamp for periodic cleanup. |

---

## 3. Indexing Strategy (What & Why)

| Index Name | Table & Definition | Why It Is Needed |
| :--- | :--- | :--- |
| `users_pkey` (auto) | `users (id)` | Primary key lookup by UUID. |
| `uq_users_username` (auto) | `users (username)` | Fast login/lookup by username and uniqueness enforcement. |
| `uq_users_email` (auto) | `users (email)` | Fast lookup by email and uniqueness enforcement. |
| `todos_pkey` (auto) | `todos (id)` | Direct lookup/update/delete of a single todo by UUID. |
| `idx_todos_user_status` | `todos (user_id, status) STORING (title, priority, due_date, version, updated_at)` | Optimizes the most frequent read query (*get all pending/completed todos for a user*). Using CockroachDB's `STORING` clause turns this into a **covering index**, eliminating an extra cross-node primary-key lookup. |
| `idx_todos_user_created` | `todos (user_id, created_at DESC)` | Supports sorted/paginated feeds per user (`ORDER BY created_at DESC LIMIT N`). Prefixing with `user_id` prevents a global monotonic timestamp hotspot. |
| `idempotency_keys_pkey` (auto) | `idempotency_keys (user_id, idempotency_key)` | Single-key lookup inside the write transaction to check if a request already ran. |
| `idx_idempotency_expires_hash` | `idempotency_keys (expires_at) USING HASH` | Allows fast background/cron cleanup of expired records (`DELETE FROM idempotency_keys WHERE expires_at < now()`). |

---

## 4. Distributed Database Design Decisions (CockroachDB v23.1)

1. **`UUID` Primary Keys Instead of `SERIAL`:**
   - In CockroachDB, tables are split into contiguous 64 MiB key-value **Ranges** replicated across nodes via Raft.
   - Sequential keys (`SERIAL` / `AUTO_INCREMENT`) append every new row to the *last* range, overloading a single Raft leaseholder node (**write hotspot**).
   - `gen_random_uuid()` produces uniformly distributed keys, spreading concurrent inserts across all 2–4 nodes so load testing demonstrates true multi-node utilization.

2. **Avoiding Monotonic Index Hotspots:**
   - A standalone index on `todos(created_at)` would recreate the same single-range write hotspot on every `INSERT`.
   - Making `user_id` the leading column (`(user_id, created_at DESC)`) distributes index writes across users while still sorting efficiently per user.

3. **Covering Indexes (`STORING`):**
   - In a distributed database, a non-covering secondary index lookup requires two steps across potentially different nodes: read the secondary index to find `id`, then fetch the full row from the primary index.
   - Including frequently read columns in `STORING (...)` allows CockroachDB to satisfy list queries in a single range scan.

4. **CockroachDB v23.1 Type Compatibility:**
   - Uses `TIMESTAMPTZ` (timezone-aware UTC timestamps), `JSONB` (binary JSON, standard in CRDB), `STRING` / `INT2` / `INT4`, and avoids PostgreSQL-specific triggers or extensions that do not translate cleanly to distributed clusters.

---

## 5. API Operations ↔ Schema Mapping (Contract for Persons 3, 4 & 5)

| Operation | HTTP Endpoint | Tables & Indexes Used | Transaction / Reliability Notes (Person 4) |
| :--- | :--- | :--- | :--- |
| Create User | `POST /api/v1/users` | `users` (`uq_users_username`, `uq_users_email`) | Handle unique constraint violation (`23505`) -> `409 Conflict`. |
| List User Todos | `GET /api/v1/users/{user_id}/todos?status=...` | `todos` (`idx_todos_user_status` or `idx_todos_user_created`) | Read-only query; single-index scan via covering index when filtered by `status`. |
| Create Todo | `POST /api/v1/users/{user_id}/todos` | `todos`, `idempotency_keys` | Wrap `idempotency_keys` check + `INSERT INTO todos` + `INSERT INTO idempotency_keys` in **one transaction** with `40001` retry loop. |
| Get Single Todo | `GET /api/v1/todos/{id}` | `todos` (`todos_pkey`) | Point lookup by UUID. |
| Update Todo | `PATCH /api/v1/todos/{id}` | `todos` (`todos_pkey`) | Optionally check `AND version = $expected_version`, increment `version = version + 1`, set `updated_at = now()`, wrap in `40001` retry loop. |
| Delete Todo | `DELETE /api/v1/todos/{id}` | `todos` (`todos_pkey`) | Idempotent by nature (`204` or `404`). |

---

## 6. How to Apply & Verify (Instructions for Person 2)

Once the CockroachDB v23.1 cluster (2–4 nodes) is initialized and running:

```bash
# 1. Apply the schema
cockroach sql --insecure --host=<node-or-haproxy-host>:26257 -f db/schema.sql

# 2. Load sample seed data (optional, recommended for initial API testing)
cockroach sql --insecure --host=<node-or-haproxy-host>:26257 -f db/seed.sql

# 3. Run verification & EXPLAIN checks
cockroach sql --insecure --host=<node-or-haproxy-host>:26257 -f db/verify.sql
```

*(Replace `--insecure` with `--certs-dir=...` if running a secure cluster.)*
