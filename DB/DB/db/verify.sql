-- ============================================================================
-- Verification & Sanity Test Script for CockroachDB v23.1
-- Run after schema.sql and seed.sql to verify tables, indexes, constraints,
-- optimistic concurrency updates, and query plans.
-- ============================================================================

USE todo_app;

-- 1. Verify tables and indexes exist
SHOW TABLES;
SHOW INDEXES FROM users;
SHOW INDEXES FROM todos;
SHOW INDEXES FROM idempotency_keys;

-- 2. Verify seed counts
SELECT 'users' AS table_name, count(*) AS row_count FROM users
UNION ALL
SELECT 'todos' AS table_name, count(*) AS row_count FROM todos
UNION ALL
SELECT 'idempotency_keys' AS table_name, count(*) AS row_count FROM idempotency_keys;

-- 3. Verify covering index (idx_todos_user_status) is used without full table scan
EXPLAIN
SELECT id, title, priority, due_date, version, updated_at
FROM todos
WHERE user_id = '11111111-1111-4111-8111-111111111111'
  AND status = 'pending';

-- 4. Verify pagination index (idx_todos_user_created) is used
EXPLAIN
SELECT id, title, status, created_at
FROM todos
WHERE user_id = '11111111-1111-4111-8111-111111111111'
ORDER BY created_at DESC
LIMIT 20;

-- 5. Test optimistic concurrency update (version check & increment)
UPDATE todos
SET status = 'completed',
    version = version + 1,
    updated_at = now()
WHERE id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa3'
  AND version = 1
RETURNING id, status, version, updated_at;

-- Restore row back to original seed state
UPDATE todos
SET status = 'pending',
    version = 1,
    updated_at = now()
WHERE id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa3';

-- 6. Test ON DELETE CASCADE with a temporary user and todo
BEGIN;
INSERT INTO users (id, username, email)
VALUES ('99999999-9999-4999-8999-999999999999', 'temp_test_user', 'temp@example.com');

INSERT INTO todos (id, user_id, title)
VALUES ('99999999-9999-4999-8999-999999999991', '99999999-9999-4999-8999-999999999999', 'Temp todo');

DELETE FROM users WHERE id = '99999999-9999-4999-8999-999999999999';

-- Expect 0 rows after cascade delete
SELECT count(*) AS remaining_temp_todos
FROM todos
WHERE id = '99999999-9999-4999-8999-999999999991';
ROLLBACK;
