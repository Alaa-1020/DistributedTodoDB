# Database Requirements Specification — Todo List API

**Course:** Distributed Database Systems (Fall 2026)  
**Application:** Simple Todo List REST API  
**Target DBMS:** CockroachDB v23.1 (Distributed 2–4 Node Cluster)  
**Phase:** Phase 1 — Requirements Analysis (Pre-ERD)

---

## 1. System Overview & Scope

The system is a distributed **Todo List REST API** that allows multiple users to create, view, filter, update, and delete personal todo tasks reliably across a multi-node CockroachDB cluster. Because the backend operates in a distributed environment where transaction retries (`40001` serialization failures), concurrent writes, and node/connection failovers occur, the database must also track request idempotency and task versions.

---

## 2. Entities & Attribute Requirements

### 2.1 User (`users`)
- The system stores registered users who own todo items.
- Each user is uniquely identified by a globally unique identifier (`id`), generated randomly as a UUID to distribute data evenly across cluster nodes.
- Each user must have a non-empty `username` and a non-empty `email`, both of which must be unique across the entire system.
- The system records the exact timestamp (`created_at`) when a user account is created.

### 2.2 Todo Task (`todos`)
- The system stores todo tasks created by users.
- Each todo task is uniquely identified by a randomly generated UUID (`id`).
- Each todo task must have a non-empty `title` (up to 255 characters) and may optionally have a longer text `description` and an optional `due_date`.
- Each todo task has a `status` indicating its progress, which defaults to `'pending'` and can only take one of three valid values: `'pending'`, `'in_progress'`, or `'completed'`.
- Each todo task has a numeric `priority` level between `1` (High) and `3` (Low), defaulting to `2` (Medium).
- Each todo task maintains a positive integer `version` (starting at `1`) that increments on every modification to support safe concurrent updates.
- The system records when each todo task was created (`created_at`) and when it was last modified (`updated_at`).

### 2.3 Idempotency Key (`idempotency_keys`)
- To satisfy the **idempotent sends** requirement during transaction retries or network failovers, the system stores processed write request keys.
- Each idempotency record is uniquely identified by the combination of the owning `user_id` and the client-provided `idempotency_key`.
- Each record stores the HTTP `request_method`, `request_path`, and a SHA-256 `request_hash` of the payload so the system can detect if a key is accidentally reused with different data.
- Each record stores the original `response_status` (valid HTTP status code `100`–`599`) and `response_body` (as JSONB) so the exact response can be replayed safely if the client retries the same request.
- Each record tracks `created_at` and an `expires_at` timestamp (defaulting to 24 hours after creation) so expired keys can be cleaned up periodically.

---

## 3. Relationships & Business Rules (Sentence Form)

1. **User ↔ Todo Ownership (`1 : N`)**
   - A **User** may create and own **zero, one, or many Todos** (`0..*`).
   - Every **Todo** must belong to **exactly one User** (`1..1`); an orphan todo without an owner is not allowed.
   - *Deletion rule:* If a **User** is deleted from the system, all **Todos** belonging to that user must be deleted automatically (`ON DELETE CASCADE`).

2. **User ↔ Idempotency Key Scoping (`1 : N`)**
   - A **User** may generate **zero, one, or many Idempotency Keys** (`0..*`) across their write API requests.
   - Every **Idempotency Key** record must be associated with **exactly one User** (`1..1`), ensuring that two different users sending the same key string never conflict with one another.
   - *Deletion rule:* If a **User** is deleted from the system, all **Idempotency Keys** associated with that user are also deleted automatically (`ON DELETE CASCADE`).

3. **Todo ↔ Idempotency Key (Logical / Operational Relationship)**
   - An idempotency record caches the HTTP response of a write operation (such as creating a todo) rather than owning a permanent foreign key to a todo, because the todo may later be updated or deleted while the cached response remains valid until `expires_at`.

---

## 4. Functional & Query Requirements (Driving Indexes)

The database must efficiently support the following core operations across the distributed cluster:

1. **User Registration & Lookup:** Create a new user and look up users by `id`, `username`, or `email` without duplicate usernames or emails.
2. **Create Todo (Idempotent):** Check for an existing `(user_id, idempotency_key)`, insert a new todo, and store the idempotency response inside a single atomic transaction.
3. **List & Filter Todos by Status:** Retrieve all todos belonging to a specific user filtered by `status` (e.g., all `'pending'` tasks) in a single-index lookup without scanning unrelated nodes/rows.
4. **List & Paginate Recent Todos:** Retrieve a user's todos sorted from newest to oldest (`created_at DESC`).
5. **Update & Delete Todo:** Look up a single todo by its `id`, verify/increment `version` on updates, and remove a todo on deletion.
6. **Idempotency Cleanup:** Efficiently identify and purge expired records where `expires_at < now()`.

---

## 5. Non-Functional Distributed Requirements

1. **Multi-Node Distribution:** All primary keys (`users.id`, `todos.id`) use random UUIDs instead of sequential integers so concurrent insertions during load testing distribute evenly across all 2–4 CockroachDB nodes without creating write hotspots.
2. **Hotspot-Free Sorting:** Timestamp-based queries are always scoped by `user_id` first (`(user_id, created_at DESC)`) rather than indexing `created_at` globally.
3. **Fault Tolerance & Retries:** Schema constraints (`CHECK`, `UNIQUE`, `FOREIGN KEY`) and row versioning work alongside CockroachDB's serializable isolation and application-level `40001` retry logic to guarantee data consistency even if a cluster node goes down mid-operation.
