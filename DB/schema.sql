-- ============================================================================
-- Distributed Database Systems Project - Phase 1
-- Application: Simple Todo List REST API
-- Target DBMS: CockroachDB v23.1
-- ============================================================================

CREATE DATABASE IF NOT EXISTS todo_app;
USE todo_app;

-- ----------------------------------------------------------------------------
-- 1. Users Table
-- Uses UUID (gen_random_uuid()) instead of SERIAL to avoid write hotspots
-- and distribute rows evenly across CockroachDB ranges/nodes.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS users (
    id         UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    username   STRING(50)  NOT NULL,
    email      STRING(255) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT uq_users_username UNIQUE (username),
    CONSTRAINT uq_users_email    UNIQUE (email),
    CONSTRAINT chk_users_username_not_empty CHECK (length(trim(username)) > 0),
    CONSTRAINT chk_users_email_not_empty    CHECK (length(trim(email)) > 0)
);

-- ----------------------------------------------------------------------------
-- 2. Todos Table
-- Core entity owned by a user. Includes a `version` column to support
-- optimistic concurrency control during concurrent updates / retries.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS todos (
    id          UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     UUID        NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title       STRING(255) NOT NULL,
    description STRING,
    status      STRING(20)  NOT NULL DEFAULT 'pending',
    priority    INT2        NOT NULL DEFAULT 2,
    due_date    TIMESTAMPTZ,
    version     INT4        NOT NULL DEFAULT 1,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT chk_todos_title_not_empty CHECK (length(trim(title)) > 0),
    CONSTRAINT chk_todos_status_valid    CHECK (status IN ('pending', 'in_progress', 'completed')),
    CONSTRAINT chk_todos_priority_range  CHECK (priority BETWEEN 1 AND 3),
    CONSTRAINT chk_todos_version_pos     CHECK (version >= 1)
);

-- Covering index for the primary list/filter query:
--   SELECT id, title, status, priority, due_date, updated_at
--   FROM todos WHERE user_id = $1 AND status = $2;
-- STORING avoids a second cross-node round-trip to the primary table.
CREATE INDEX IF NOT EXISTS idx_todos_user_status
    ON todos (user_id, status)
    STORING (title, priority, due_date, version, updated_at);

-- Composite index for paginated user todo feeds sorted newest-first.
-- Prefixed with user_id to avoid a global monotonic timestamp write hotspot.
CREATE INDEX IF NOT EXISTS idx_todos_user_created
    ON todos (user_id, created_at DESC);

-- ----------------------------------------------------------------------------
-- 3. Idempotency Keys Table
-- Supports idempotent write requests across transaction retries and network
-- failovers (Person 4 requirement). Scoped per (user_id, idempotency_key).
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS idempotency_keys (
    user_id         UUID        NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    idempotency_key STRING(255) NOT NULL,
    request_method  STRING(10)  NOT NULL,
    request_path    STRING(255) NOT NULL,
    request_hash    STRING(64)  NOT NULL,
    response_status INT2        NOT NULL,
    response_body   JSONB       NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at      TIMESTAMPTZ NOT NULL DEFAULT (now() + INTERVAL '24 hours'),

    PRIMARY KEY (user_id, idempotency_key),
    CONSTRAINT chk_idem_key_not_empty    CHECK (length(trim(idempotency_key)) > 0),
    CONSTRAINT chk_idem_method_not_empty CHECK (length(trim(request_method)) > 0),
    CONSTRAINT chk_idem_status_valid     CHECK (response_status BETWEEN 100 AND 599)
);

-- Index to efficiently delete or sweep expired idempotency records.
CREATE INDEX IF NOT EXISTS idx_idempotency_expires_hash
    ON idempotency_keys (expires_at) USING HASH;