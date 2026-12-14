
import logging
import os
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import httpx
import psycopg

import db

API_URL = os.getenv("API_URL", "http://localhost:8000")
CONCURRENCY = 10
failures = []

logging.basicConfig(format="    [%(levelname)s] %(message)s")


def check(condition, message):
    print(f"  {'PASS' if condition else 'FAIL'}  {message}")
    if not condition:
        failures.append(message)


def section(title):
    print(f"\n=== {title} ===")


# --------------------------------------------------------------------------
# Unit tests: inject errors into run_in_tx (no database needed)
# --------------------------------------------------------------------------
class FakeConn:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.outcome = "rollback" if exc_type else "commit"
        return False

    def close(self):
        self.closed = True


@contextmanager
def fake_database():
    """Swap db.get_conn for a fake and record the connections it hands out."""
    conns, real = [], db.get_conn

    def fake_get_conn():
        conns.append(FakeConn())
        return conns[-1]

    db.get_conn = fake_get_conn
    try:
        yield conns
    finally:
        db.get_conn = real


def failing_op(error, times):
    calls = []

    def op(conn):
        calls.append(1)
        if len(calls) <= times:
            raise error("injected for test")
        return "done"

    return op, calls


def test_retry_unit():
    serialization = psycopg.errors.SerializationFailure

    section("Unit: 40001 on the first 3 attempts, then success")
    op, calls = failing_op(serialization, times=3)
    with fake_database() as conns:
        result = db.run_in_tx(op, max_retries=5, base_delay=0.05)
    check(result == "done" and len(calls) == 4, f"succeeded on attempt {len(calls)}")
    check([c.outcome for c in conns] == ["rollback"] * 3 + ["commit"],
          "3 rollbacks, then 1 commit")
    check(all(getattr(c, "closed", False) for c in conns), "every connection closed")

    section("Unit: 40001 on every attempt")
    op, calls = failing_op(serialization, times=99)
    raised = None
    with fake_database():
        try:
            db.run_in_tx(op, max_retries=5, base_delay=0.01)
        except serialization as exc:
            raised = exc
    check(isinstance(raised, psycopg.OperationalError),
          "re-raised as OperationalError (API answers 503)")
    check(len(calls) == 6, f"1 attempt + 5 retries (got {len(calls)} calls)")

    section("Unit: constraint violations are NOT retried")
    for error in (psycopg.errors.UniqueViolation,
                  psycopg.errors.ForeignKeyViolation,
                  psycopg.errors.CheckViolation):
        op, calls = failing_op(error, times=99)
        with fake_database():
            try:
                db.run_in_tx(op)
            except error:
                pass
        check(len(calls) == 1, f"{error.__name__}: raised after 1 call")


# --------------------------------------------------------------------------
# Live tests: API + cluster
# --------------------------------------------------------------------------
def count_rows(user_id, title):
    """Count todos straight from the database, bypassing the API."""
    def op(conn):
        return conn.execute(
            "SELECT count(*) AS n FROM todos WHERE user_id = %s AND title = %s",
            (user_id, title),
        ).fetchone()["n"]

    return db.run_in_tx(op)


def post_todo(client, user_id, title, key):
    return client.post(f"/users/{user_id}/todos", json={"title": title},
                       headers={"Idempotency-Key": key})


def check_replays(responses, user_id, title):
    codes = [r.status_code for r in responses]
    check(set(codes) == {201}, f"all {len(codes)} responses are 201 (got {codes})")
    if set(codes) != {201}:
        return
    ids = {r.json()["id"] for r in responses}
    check(len(ids) == 1, f"all returned the same todo id: {ids}")
    check(all(r.json() == responses[0].json() for r in responses), "identical bodies")
    n = count_rows(user_id, title)
    check(n == 1, f"rows in the database: {n}")


def test_api(client):
    tag = uuid.uuid4().hex[:8]
    r = client.post("/users", json={"username": f"rel_{tag}", "email": f"rel_{tag}@test.com"})
    r.raise_for_status()
    user_id = r.json()["id"]

    section("Idempotency: 5 sequential identical requests")
    key, title = str(uuid.uuid4()), f"sequential {tag}"
    check_replays([post_todo(client, user_id, title, key) for _ in range(5)], user_id, title)

    section(f"Idempotency: {CONCURRENCY} simultaneous identical requests (3 rounds)")
    for round_no in range(1, 4):
        key, title = str(uuid.uuid4()), f"concurrent {round_no} {tag}"
        barrier = threading.Barrier(CONCURRENCY)

        def send(_):
            barrier.wait()  # release all threads at the same moment
            return post_todo(client, user_id, title, key)

        print(f"  round {round_no}:")
        with ThreadPoolExecutor(CONCURRENCY) as pool:
            responses = list(pool.map(send, range(CONCURRENCY)))
        check_replays(responses, user_id, title)

    section("Idempotency: same key, different payload")
    key = str(uuid.uuid4())
    first = post_todo(client, user_id, f"original {tag}", key)
    second = post_todo(client, user_id, f"changed {tag}", key)
    check(first.status_code == 201, f"first request: {first.status_code}")
    check(second.status_code == 409, f"second request: {second.status_code} {second.text}")
    check(count_rows(user_id, f"changed {tag}") == 0, "no row for the rejected payload")

    section("Idempotency: invalid keys")
    for label, bad_key in (("empty", ""), ("256 characters", "k" * 256)):
        r = post_todo(client, user_id, f"bad key {tag}", bad_key)
        check(r.status_code == 422, f"{label} key: {r.status_code}")


def test_real_contention(client):
    section("Retry: real 40001 from two conflicting transactions")
    tag = uuid.uuid4().hex[:8]
    r = client.post("/users", json={"username": f"occ_{tag}", "email": f"occ_{tag}@test.com"})
    r.raise_for_status()
    user_id = r.json()["id"]
    r = client.post(f"/users/{user_id}/todos", json={"title": "contended"})
    r.raise_for_status()
    todo_id = r.json()["id"]

    barrier = threading.Barrier(2)
    attempts = []

    def worker(name):
        first = True

        def op(conn):
            nonlocal first
            attempts.append(name)
            version = conn.execute(
                "SELECT version FROM todos WHERE user_id = %s AND id = %s",
                (user_id, todo_id),
            ).fetchone()["version"]
            if first:
                first = False
                barrier.wait(timeout=10)  # both have read the old version
            conn.execute(
                "UPDATE todos SET version = %s WHERE user_id = %s AND id = %s",
                (version + 1, user_id, todo_id),
            )

        db.run_in_tx(op)

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(worker, ["A", "B"]))

    version = client.get(f"/users/{user_id}/todos/{todo_id}").json()["version"]
    check(len(attempts) > 2, f"a transaction was retried (attempts: {attempts})")
    check(version == 3, f"no lost update: version went 1 -> {version}")


if __name__ == "__main__":
    test_retry_unit()
    if "--unit-only" not in sys.argv:
        with httpx.Client(base_url=API_URL, timeout=30) as client:
            test_api(client)
            test_real_contention(client)

    print(f"\n{'ALL TESTS PASSED' if not failures else f'{len(failures)} CHECK(S) FAILED'}")
    sys.exit(1 if failures else 0)