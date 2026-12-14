# Member 6: API load testing

`load_test.py` measures the Todo API using concurrent HTTP requests. It uses
only the Python standard library, so it does not add a dependency to the
backend's `requirements.txt`.

## What it measures

- **Unique todo inserts:** each request has its own idempotency key, so each
  successful request should create one row. Reports throughput and mean, p50,
  p95, and maximum response time.
- **Same-key concurrent creates:** sends identical requests at once with one
  shared `Idempotency-Key`. All responses should be HTTP 201 and return the
  same todo ID.
- **Concurrent updates to one todo:** sends several updates with the same
  starting version. One should return HTTP 200; the others should return HTTP
  409 after optimistic concurrency detects the stale version.
- **Node routing:** samples `/health`, counts the CockroachDB `node_id` values,
  and reports the nodes observed. Use DB Console screenshots alongside this
  count as evidence of cluster utilization.

The script creates todos with a unique `p6_<run-id>_` title prefix and deletes
those todos through the API after measurements. Pass `--keep-data` to retain
them. Cleanup time is excluded from the load measurements.

## Run

Start the three-node cluster, apply `schema.sql` and `seed.sql`, then start the
backend from its `backend/` directory. Copy `load_test.py` into that directory
and run:

```powershell
python load_test.py --workers 16 --creates 200 --output load_results.json
```

The default user is Alice from `seed.sql`. To use a different existing user or
API address, pass the UUID explicitly (Bob's seeded UUID is shown here):

```powershell
python load_test.py --base-url http://127.0.0.1:8000 --user-id 22222222-2222-4222-8222-222222222222
```

The run prints one line per scenario and saves detailed results to JSON when
`--output` is supplied. Defaults can be adjusted with `--workers`, `--creates`,
`--idempotency-requests`, `--update-contenders`, `--health-requests`, and
`--timeout`.

## Evidence for the report

Save the JSON results, console output, and DB Console screenshots from before
and during the run. The `/health` counts show which nodes served the sampled
connections; the DB Console provides the cluster-level utilization and
replication view. Record the machine, worker count, request count, and whether
the app and database ran on the same laptop when comparing response times.

`test_reliability.py` already checks retry behavior and idempotency correctness;
this script adds measured throughput and latency under load.
