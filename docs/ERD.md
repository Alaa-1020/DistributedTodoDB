# Entity Relationship Diagram (ERD) — Todo List API

## Visual Diagram (Mermaid)

```mermaid
erDiagram
    users ||--o{ todos : "owns"
    users ||--o{ idempotency_keys : "scopes"

    users {
        UUID id PK "DEFAULT gen_random_uuid()"
        STRING(50) username UK "NOT NULL"
        STRING(255) email UK "NOT NULL"
        TIMESTAMPTZ created_at "NOT NULL, DEFAULT now()"
    }

    todos {
        UUID id PK "DEFAULT gen_random_uuid()"
        UUID user_id FK "NOT NULL -> users(id) ON DELETE CASCADE"
        STRING(255) title "NOT NULL"
        STRING description "NULL"
        STRING(20) status "NOT NULL, DEFAULT 'pending' (pending|in_progress|completed)"
        INT2 priority "NOT NULL, DEFAULT 2 (1..3)"
        TIMESTAMPTZ due_date "NULL"
        INT4 version "NOT NULL, DEFAULT 1"
        TIMESTAMPTZ created_at "NOT NULL, DEFAULT now()"
        TIMESTAMPTZ updated_at "NOT NULL, DEFAULT now()"
    }

    idempotency_keys {
        UUID user_id PK,FK "NOT NULL -> users(id) ON DELETE CASCADE"
        STRING(255) idempotency_key PK "NOT NULL"
        STRING(10) request_method "NOT NULL"
        STRING(255) request_path "NOT NULL"
        STRING(64) request_hash "NOT NULL"
        INT2 response_status "NOT NULL"
        JSONB response_body "NOT NULL"
        TIMESTAMPTZ created_at "NOT NULL, DEFAULT now()"
        TIMESTAMPTZ expires_at "NOT NULL, DEFAULT now() + 24h"
    }
```

## Relationships Summary

| Relationship | Cardinality | Foreign Key | Delete Behavior | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| `users` → `todos` | `1 : N` | `todos.user_id` → `users.id` | `ON DELETE CASCADE` | Each todo belongs to a user; deleting a user removes their todos atomically. |
| `users` → `idempotency_keys` | `1 : N` | `idempotency_keys.user_id` → `users.id` | `ON DELETE CASCADE` | Idempotency keys are scoped per user so identical keys from different users never collide. |

> **Tip for the Final PDF Report:** You can paste the Mermaid block above into [mermaid.live](https://mermaid.live/) or VS Code / GitHub Markdown preview to export a crisp PNG/SVG image of the ERD for the final project PDF report.
