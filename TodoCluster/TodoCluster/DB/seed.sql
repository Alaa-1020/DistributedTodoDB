-- ============================================================================
-- Seed Data for Todo List API (CockroachDB v23.1)
-- Idempotent seed script using fixed UUIDs for predictable local/cluster tests
-- ============================================================================

USE todo_app;

-- Sample Users
INSERT INTO users (id, username, email) VALUES
    ('11111111-1111-4111-8111-111111111111', 'alice', 'alice@example.com'),
    ('22222222-2222-4222-8222-222222222222', 'bob',   'bob@example.com')
ON CONFLICT (id) DO NOTHING;

-- Sample Todos
INSERT INTO todos (id, user_id, title, description, status, priority, due_date) VALUES
    (
        'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1',
        '11111111-1111-4111-8111-111111111111',
        'Design CockroachDB schema',
        'Create tables, constraints, and distributed-friendly indexes',
        'completed',
        1,
        now() + INTERVAL '1 day'
    ),
    (
        'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa2',
        '11111111-1111-4111-8111-111111111111',
        'Spin up 3-node cluster',
        'Verify node communication and HAProxy failover',
        'in_progress',
        1,
        now() + INTERVAL '2 days'
    ),
    (
        'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa3',
        '11111111-1111-4111-8111-111111111111',
        'Implement retry loop in psycopg3',
        'Handle 40001 serialization failures cleanly',
        'pending',
        2,
        now() + INTERVAL '3 days'
    ),
    (
        'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbb1',
        '22222222-2222-4222-8222-222222222222',
        'Prepare load test script',
        'Run concurrent inserts and verify multi-node utilization',
        'pending',
        2,
        now() + INTERVAL '5 days'
    )
ON CONFLICT (id) DO NOTHING;

-- Sample Idempotency Record
INSERT INTO idempotency_keys (
    user_id,
    idempotency_key,
    request_method,
    request_path,
    request_hash,
    response_status,
    response_body
) VALUES (
    '11111111-1111-4111-8111-111111111111',
    'seed-req-0001',
    'POST',
    '/api/v1/todos',
    'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
    201,
    '{"id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1", "title": "Design CockroachDB schema", "status": "completed"}'::JSONB
)
ON CONFLICT (user_id, idempotency_key) DO NOTHING;
