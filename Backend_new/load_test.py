"""Concurrent load and latency checks for the Distributed Todo API.

Uses only the Python standard library. Run it from the backend folder after the
CockroachDB cluster and FastAPI app are available.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


SEEDED_ALICE_ID = "11111111-1111-4111-8111-111111111111"


def call_api(
    base_url: str,
    method: str,
    path: str,
    timeout: float,
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    url = base_url.rstrip("/") + path
    request_headers = {"Accept": "application/json"}
    if payload is not None:
        request_headers["Content-Type"] = "application/json"
    if headers:
        request_headers.update(headers)
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url, data=data, headers=request_headers, method=method
    )

    started = time.perf_counter()
    status: int | None = None
    raw = b""
    error: str | None = None
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = response.status
            raw = response.read()
    except urllib.error.HTTPError as exc:
        status = exc.code
        raw = exc.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        error = str(getattr(exc, "reason", exc))[:240]

    elapsed_ms = (time.perf_counter() - started) * 1000
    body: Any = None
    if raw:
        try:
            body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            body = raw.decode("utf-8", errors="replace")[:500]
    return {
        "status": status,
        "latency_ms": elapsed_ms,
        "body": body,
        "error": error,
    }


def run_batch(
    name: str,
    count: int,
    workers: int,
    operation: Callable[[int], dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=min(workers, count)) as pool:
        responses = list(pool.map(operation, range(count)))
    elapsed_s = time.perf_counter() - started
    latencies = sorted(response["latency_ms"] for response in responses)
    statuses = Counter(
        str(response["status"])
        if response["status"] is not None
        else "transport_error"
        for response in responses
    )
    percentile = lambda p: latencies[max(0, math.ceil(p * len(latencies)) - 1)]
    summary = {
        "name": name,
        "requests": count,
        "workers": min(workers, count),
        "duration_s": elapsed_s,
        "throughput_rps": count / elapsed_s if elapsed_s else 0.0,
        "latency_ms": {
            "mean": statistics.fmean(latencies) if latencies else 0.0,
            "p50": percentile(0.50) if latencies else 0.0,
            "p95": percentile(0.95) if latencies else 0.0,
            "max": max(latencies) if latencies else 0.0,
        },
        "status_counts": dict(statuses),
        "errors": [
            {"status": r["status"], "error": r["error"], "body": r["body"]}
            for r in responses
            if r["status"] not in (200, 201, 204) or r["error"]
        ][:10],
    }
    print(
        f"{name}: {count} requests / {elapsed_s:.2f}s = "
        f"{summary['throughput_rps']:.2f} req/s; "
        f"mean {summary['latency_ms']['mean']:.1f} ms, "
        f"p50 {summary['latency_ms']['p50']:.1f} ms, "
        f"p95 {summary['latency_ms']['p95']:.1f} ms, "
        f"max {summary['latency_ms']['max']:.1f} ms; statuses {dict(statuses)}"
    )
    return responses, summary


def all_status(responses: list[dict[str, Any]], expected: int) -> bool:
    return all(response["status"] == expected for response in responses)


def fetch_run_todos(
    base_url: str, user_id: str, title_prefix: str, timeout: float
) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    offset = 0
    while True:
        query = urllib.parse.urlencode({"limit": 100, "offset": offset})
        response = call_api(
            base_url, "GET", f"/users/{user_id}/todos?{query}", timeout
        )
        if response["status"] != 200 or not isinstance(response["body"], list):
            raise RuntimeError(
                f"Could not list test todos for cleanup: "
                f"HTTP {response['status']} {response['body'] or response['error']}"
            )
        page = response["body"]
        found.extend(
            todo
            for todo in page
            if isinstance(todo, dict)
            and str(todo.get("title", "")).startswith(title_prefix)
        )
        if len(page) < 100:
            return found
        offset += len(page)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Measure Todo API load, latency, idempotency, and node routing."
    )
    parser.add_argument(
        "--base-url", default=os.getenv("API_URL", "http://127.0.0.1:8000")
    )
    parser.add_argument(
        "--user-id",
        default=os.getenv("LOAD_TEST_USER_ID", SEEDED_ALICE_ID),
        help="Existing user UUID (defaults to Alice from seed.sql).",
    )
    parser.add_argument("--workers", type=int, default=16)
    parser.add_argument("--creates", type=int, default=200)
    parser.add_argument("--idempotency-requests", type=int, default=20)
    parser.add_argument("--update-contenders", type=int, default=16)
    parser.add_argument("--health-requests", type=int, default=90)
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--keep-data", action="store_true")
    parser.add_argument(
        "--output",
        type=Path,
        help="Optional JSON results path. Defaults to printing results only.",
    )
    args = parser.parse_args()
    for name in (
        "workers",
        "creates",
        "idempotency_requests",
        "update_contenders",
        "health_requests",
    ):
        if getattr(args, name) < 1:
            parser.error(f"--{name.replace('_', '-')} must be at least 1")
    if args.timeout <= 0:
        parser.error("--timeout must be greater than 0")
    return args


def main() -> int:
    args = parse_args()
    run_id = datetime.now(timezone.utc).strftime("%H%M%S") + "_" + uuid.uuid4().hex[:6]
    title_prefix = f"p6_{run_id}_"
    user_path = f"/users/{args.user_id}/todos"
    summaries: list[dict[str, Any]] = []
    checks: dict[str, bool] = {}

    print(f"API: {args.base_url}")
    print(f"User: {args.user_id}; workers: {args.workers}; run: {run_id}")

    health = call_api(args.base_url, "GET", "/health", args.timeout)
    if health["status"] != 200:
        detail = health["body"] or health["error"]
        print(
            f"Cannot reach a healthy API at {args.base_url}: "
            f"HTTP {health['status']} {detail}",
            file=sys.stderr,
        )
        return 2

    try:
        # Unique keys create unique rows, giving a clean insert throughput rate.
        def unique_create(index: int) -> dict[str, Any]:
            return call_api(
                args.base_url,
                "POST",
                user_path,
                args.timeout,
                {"title": f"{title_prefix}insert_{index}"},
                {"Idempotency-Key": f"p6-{run_id}-insert-{index}"},
            )

        unique_responses, summary = run_batch(
            "unique todo inserts", args.creates, args.workers, unique_create
        )
        summaries.append(summary)
        unique_ids = [
            response["body"].get("id")
            for response in unique_responses
            if isinstance(response["body"], dict)
        ]
        checks["all_unique_inserts_created_once"] = (
            all_status(unique_responses, 201)
            and len(unique_ids) == args.creates
            and len(set(unique_ids)) == args.creates
        )

        # All requests intentionally share one key and identical body.
        shared_key = f"p6-{run_id}-shared"
        shared_title = f"{title_prefix}idem_shared"

        def same_key_create(_: int) -> dict[str, Any]:
            return call_api(
                args.base_url,
                "POST",
                user_path,
                args.timeout,
                {"title": shared_title},
                {"Idempotency-Key": shared_key},
            )

        idem_responses, summary = run_batch(
            "same-key concurrent creates",
            args.idempotency_requests,
            args.workers,
            same_key_create,
        )
        summaries.append(summary)
        idem_ids = [
            response["body"].get("id")
            for response in idem_responses
            if isinstance(response["body"], dict)
        ]
        checks["same_key_returns_one_todo"] = (
            all_status(idem_responses, 201)
            and len(idem_ids) == args.idempotency_requests
            and len(set(idem_ids)) == 1
            and all(response["body"] == idem_responses[0]["body"] for response in idem_responses)
        )

        # A fresh todo receives concurrent PUTs with the same starting version.
        setup = call_api(
            args.base_url,
            "POST",
            user_path,
            args.timeout,
            {"title": f"{title_prefix}update_target"},
            {"Idempotency-Key": f"p6-{run_id}-update-setup"},
        )
        if setup["status"] != 201 or not isinstance(setup["body"], dict):
            raise RuntimeError(
                f"Could not create update target: HTTP {setup['status']} "
                f"{setup['body'] or setup['error']}"
            )
        target = setup["body"]
        todo_id = target["id"]

        def same_todo_update(_: int) -> dict[str, Any]:
            return call_api(
                args.base_url,
                "PUT",
                f"{user_path}/{todo_id}",
                args.timeout,
                {"version": target["version"], "status": "in_progress"},
            )

        update_responses, summary = run_batch(
            "same-todo concurrent updates",
            args.update_contenders,
            args.workers,
            same_todo_update,
        )
        summaries.append(summary)
        update_statuses = Counter(response["status"] for response in update_responses)
        checks["one_update_wins_others_get_conflict"] = (
            update_statuses[200] == 1
            and update_statuses[409] == args.update_contenders - 1
        )

        # /health exposes the SQL node_id chosen for each fresh DB operation.
        def sample_health(_: int) -> dict[str, Any]:
            return call_api(args.base_url, "GET", "/health", args.timeout)

        health_responses, summary = run_batch(
            "health / node-routing samples",
            args.health_requests,
            args.workers,
            sample_health,
        )
        summaries.append(summary)
        node_counts = Counter(
            str(response["body"]["node_id"])
            for response in health_responses
            if response["status"] == 200
            and isinstance(response["body"], dict)
            and "node_id" in response["body"]
        )
        checks["all_health_requests_succeeded"] = all_status(health_responses, 200)
        print(f"Observed CockroachDB node IDs: {dict(node_counts)}")

        result = {
            "run_id": run_id,
            "started_at_utc": datetime.now(timezone.utc).isoformat(),
            "base_url": args.base_url,
            "user_id": args.user_id,
            "parameters": {
                "workers": args.workers,
                "creates": args.creates,
                "idempotency_requests": args.idempotency_requests,
                "update_contenders": args.update_contenders,
                "health_requests": args.health_requests,
                "timeout_s": args.timeout,
            },
            "scenarios": summaries,
            "observed_node_ids": dict(node_counts),
            "checks": checks,
            "passed": all(checks.values()),
        }

    except Exception as exc:
        print(f"Load run stopped: {exc}", file=sys.stderr)
        return 1
    finally:
        if not args.keep_data:
            try:
                test_todos = fetch_run_todos(
                    args.base_url, args.user_id, title_prefix, args.timeout
                )

                def delete_todo(todo: dict[str, Any]) -> dict[str, Any]:
                    todo_id = urllib.parse.quote(str(todo["id"]), safe="")
                    return call_api(
                        args.base_url,
                        "DELETE",
                        f"{user_path}/{todo_id}",
                        args.timeout,
                    )

                if test_todos:
                    deleted, _ = run_batch(
                        "cleanup (excluded from measurements)",
                        len(test_todos),
                        min(args.workers, 16),
                        lambda i: delete_todo(test_todos[i]),
                    )
                    cleanup_ok = all_status(deleted, 204)
                    print(
                        f"Cleanup: {len(test_todos)} run todos "
                        f"{'removed' if cleanup_ok else 'partially removed'}"
                    )
            except Exception as exc:
                print(f"Cleanup warning: {exc}", file=sys.stderr)

    print("Checks:")
    for name, passed in checks.items():
        print(f"  {'PASS' if passed else 'CHECK'}  {name}")
    print(f"Overall: {'PASS' if all(checks.values()) else 'CHECK RESULTS'}")

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(f"JSON results: {args.output}")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
