"""Todo List REST API on a CockroachDB cluster.

Run:  uvicorn main:app --reload      then open  http://localhost:8000/docs
"""
import hashlib
import json
from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

import psycopg
from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from db import run_in_tx

Status = Literal["pending", "in_progress", "completed"]

app = FastAPI(
    title="Distributed Todo API",
    description="Todo List REST API backed by a 3-node CockroachDB cluster.",
    version="1.0.0",
)

# Allows a browser frontend (added later) to call the API.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# --------------------------------------------------------------------------
# Request models (validation mirrors the CHECK constraints in schema.sql)
# --------------------------------------------------------------------------
class UserCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    username: str = Field(min_length=1, max_length=50)
    email: str = Field(
        min_length=3, max_length=255, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
    )


class TodoCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=255)
    description: Optional[str] = None
    status: Status = "pending"
    priority: int = Field(2, ge=1, le=3)  # 1 = high, 3 = low
    due_date: Optional[datetime] = None


class TodoUpdate(BaseModel):
    """Partial update. `version` is mandatory (optimistic concurrency)."""

    model_config = ConfigDict(str_strip_whitespace=True)

    version: int = Field(ge=1)
    title: Optional[str] = Field(None, min_length=1, max_length=255)
    description: Optional[str] = None
    status: Optional[Status] = None
    priority: Optional[int] = Field(None, ge=1, le=3)
    due_date: Optional[datetime] = None


# --------------------------------------------------------------------------
# Error handling: DB errors -> proper HTTP responses
# --------------------------------------------------------------------------
@app.exception_handler(psycopg.errors.UniqueViolation)
async def unique_violation(request, exc):
    return JSONResponse(
        status_code=409, content={"detail": "Already exists (duplicate username or email)"}
    )


@app.exception_handler(psycopg.errors.ForeignKeyViolation)
async def fk_violation(request, exc):
    return JSONResponse(status_code=404, content={"detail": "User not found"})


@app.exception_handler(psycopg.errors.CheckViolation)
async def check_violation(request, exc):
    return JSONResponse(status_code=422, content={"detail": "Value violates a table constraint"})


@app.exception_handler(psycopg.OperationalError)
async def db_unavailable(request, exc):
    # Covers: no node reachable, connection lost, and 40001 serialization
    # failures that persisted after all retries in run_in_tx().
    return JSONResponse(
        status_code=503,
        content={"detail": "Database temporarily unavailable, please retry"},
        headers={"Retry-After": "1"},
    )


# --------------------------------------------------------------------------
# Health (shows which cluster node served the request: handy for the demo)
# --------------------------------------------------------------------------
@app.get("/health", tags=["health"])
def health():
    def op(conn):
        return conn.execute("SELECT crdb_internal.node_id() AS node_id").fetchone()

    return run_in_tx(op, idempotent=True)


# --------------------------------------------------------------------------
# Users
# --------------------------------------------------------------------------
@app.post("/users", status_code=201, tags=["users"])
def create_user(body: UserCreate):
    def op(conn):
        return conn.execute(
            "INSERT INTO users (username, email) VALUES (%s, %s) RETURNING *",
            (body.username, body.email),
        ).fetchone()

    return run_in_tx(op)


@app.get("/users/{user_id}", tags=["users"])
def get_user(user_id: UUID):
    def op(conn):
        return conn.execute("SELECT * FROM users WHERE id = %s", (user_id,)).fetchone()

    row = run_in_tx(op, idempotent=True)
    if row is None:
        raise HTTPException(404, "User not found")
    return row


# --------------------------------------------------------------------------
# Idempotency helper (Member 4)
# --------------------------------------------------------------------------
def hash_request(method: str, path: str, body: BaseModel) -> str:
    """Deterministic SHA-256 hex digest (64 chars) of method + path + payload."""
    canonical = json.dumps(
        {"method": method, "path": path, "body": body.model_dump(mode="json")},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------
# Todos
# --------------------------------------------------------------------------
@app.post("/users/{user_id}/todos", status_code=201, tags=["todos"])
def create_todo(
    user_id: UUID,
    body: TodoCreate,
    idempotency_key: Optional[str] = Header(None),  # header: Idempotency-Key
):
    # "is not None": an empty header must be rejected, not silently ignored.
    if idempotency_key is not None and (
        not idempotency_key.strip() or len(idempotency_key) > 255
    ):
        raise HTTPException(422, "Idempotency-Key must be 1-255 non-blank characters")

    method = "POST"
    path = f"/users/{user_id}/todos"
    request_hash = hash_request(method, path, body)

    # Pure DB work, no HTTP errors: run_in_tx may re-run it after a 40001.
    def op(conn):
        if idempotency_key is not None:
            # An expired record must not block re-use of its key.
            conn.execute(
                """DELETE FROM idempotency_keys
                   WHERE user_id = %s AND idempotency_key = %s AND expires_at <= now()""",
                (user_id, idempotency_key),
            )
            stored = conn.execute(
                """SELECT request_hash, response_body FROM idempotency_keys
                   WHERE user_id = %s AND idempotency_key = %s AND expires_at > now()""",
                (user_id, idempotency_key),
            ).fetchone()
            if stored is not None:
                if stored["request_hash"] != request_hash:
                    return ("conflict", None)
                return ("ok", stored["response_body"])  # replay, no new todo

        row = conn.execute(
            """INSERT INTO todos (user_id, title, description, status, priority, due_date)
               VALUES (%s, %s, %s, %s, %s, %s) RETURNING *""",
            (user_id, body.title, body.description, body.status, body.priority, body.due_date),
        ).fetchone()

        if idempotency_key is not None:
            # Same JSON encoding FastAPI uses, so a replay equals the original.
            row = jsonable_encoder(row)
            # Same transaction as the todo: both are committed, or neither.
            conn.execute(
                """INSERT INTO idempotency_keys
                     (user_id, idempotency_key, request_method, request_path,
                      request_hash, response_status, response_body)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (user_id, idempotency_key, method, path, request_hash, 201, Jsonb(row)),
            )
        return ("ok", row)

    # With a key, running the insert twice cannot create two todos.
    safe = idempotency_key is not None
    try:
        kind, data = run_in_tx(op, idempotent=safe)  # FK violation (unknown user) -> 404 via handler
    except psycopg.errors.UniqueViolation:
        if idempotency_key is None:
            raise
        # A concurrent request with the same key committed first. Our
        # transaction (including its todo) was rolled back, so run it once
        # more: it will now find the stored record and replay it.
        kind, data = run_in_tx(op, idempotent=safe)

    if kind == "conflict":
        raise HTTPException(
            409, "Idempotency-Key already used with a different request payload"
        )
    return data


@app.get("/users/{user_id}/todos", tags=["todos"])
def list_todos(
    user_id: UUID,
    status: Optional[Status] = None,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    sql = "SELECT * FROM todos WHERE user_id = %s"
    params: list = [user_id]
    if status:
        sql += " AND status = %s"
        params.append(status)
    sql += " ORDER BY created_at DESC LIMIT %s OFFSET %s"
    params += [limit, offset]

    def op(conn):
        return conn.execute(sql, params).fetchall()

    return run_in_tx(op, idempotent=True)


@app.get("/users/{user_id}/todos/{todo_id}", tags=["todos"])
def get_todo(user_id: UUID, todo_id: UUID):
    def op(conn):
        return conn.execute(
            "SELECT * FROM todos WHERE id = %s AND user_id = %s", (todo_id, user_id)
        ).fetchone()

    row = run_in_tx(op, idempotent=True)
    if row is None:
        raise HTTPException(404, "Todo not found")
    return row


@app.put("/users/{user_id}/todos/{todo_id}", tags=["todos"])
def update_todo(user_id: UUID, todo_id: UUID, body: TodoUpdate):
    def op(conn):
        row = conn.execute(
            """UPDATE todos SET
                 title       = COALESCE(%s, title),
                 description = COALESCE(%s, description),
                 status      = COALESCE(%s, status),
                 priority    = COALESCE(%s, priority),
                 due_date    = COALESCE(%s, due_date),
                 version     = version + 1,
                 updated_at  = now()
               WHERE id = %s AND user_id = %s AND version = %s
               RETURNING *""",
            (body.title, body.description, body.status, body.priority, body.due_date,
             todo_id, user_id, body.version),
        ).fetchone()
        if row is not None:
            return ("ok", row)
        current = conn.execute(
            "SELECT version FROM todos WHERE id = %s AND user_id = %s", (todo_id, user_id)
        ).fetchone()
        return ("conflict", current) if current else ("missing", None)

    kind, data = run_in_tx(op)
    if kind == "missing":
        raise HTTPException(404, "Todo not found")
    if kind == "conflict":
        raise HTTPException(
            409,
            f"Version mismatch: todo was modified by someone else "
            f"(current version is {data['version']}). Re-fetch and retry.",
        )
    return data


@app.delete("/users/{user_id}/todos/{todo_id}", status_code=204, tags=["todos"])
def delete_todo(user_id: UUID, todo_id: UUID):
    def op(conn):
        return conn.execute(
            "DELETE FROM todos WHERE id = %s AND user_id = %s RETURNING id",
            (todo_id, user_id),
        ).fetchone()

    if run_in_tx(op) is None:
        raise HTTPException(404, "Todo not found")
    return Response(status_code=204)
