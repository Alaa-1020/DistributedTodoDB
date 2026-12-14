"""Member 5 - node failure test.

Keep the API running, start this script, then stop a node while it runs.
Usage:  python failover_test.py [seconds]
"""
import sys
import threading
import time
import uuid
from datetime import datetime

import httpx

import db

API_URL = "http://localhost:8000"
DURATION = int(sys.argv[1]) if len(sys.argv) > 1 else 90
WORKERS = 4
RUN = uuid.uuid4().hex[:6]

lock = threading.Lock()
confirmed, unconfirmed = set(), set()
log_file = open("failover_log.txt", "w", encoding="utf-8")


def log(message):
    line = f"{datetime.now():%H:%M:%S.%f}"[:-3] + "  " + message
    with lock:
        print(line)
        log_file.write(line + "\n")
        log_file.flush()


def worker(number, user_id, deadline):
    count = 0
    with httpx.Client(base_url=API_URL, timeout=30) as client:
        while time.time() < deadline:
            count += 1
            title = f"failover {RUN} w{number} #{count}"
            key = str(uuid.uuid4())  # the SAME key is re-sent on every retry
            for attempt in range(1, 11):
                start = time.time()
                try:
                    r = client.post(f"/users/{user_id}/todos",
                                    json={"title": title},
                                    headers={"Idempotency-Key": key})
                    result = str(r.status_code)
                except httpx.HTTPError as exc:
                    result = type(exc).__name__
                log(f"{title}  attempt {attempt}: {result} "
                    f"({time.time() - start:.2f} s)")
                if result == "201":
                    confirmed.add(title)
                    break
                time.sleep(1)
            else:
                unconfirmed.add(title)
            time.sleep(0.5)


def health_monitor(deadline):
    with httpx.Client(base_url=API_URL, timeout=30) as client:
        while time.time() < deadline:
            try:
                r = client.get("/health")
                log(f"HEALTH {r.status_code} {r.text}")
            except httpx.HTTPError as exc:
                log(f"HEALTH {type(exc).__name__}")
            time.sleep(1)


def main():
    r = httpx.post(f"{API_URL}/users", timeout=30, json={
        "username": f"fo_{RUN}", "email": f"fo_{RUN}@test.com"})
    r.raise_for_status()
    user_id = r.json()["id"]

    log(f"START run {RUN} for {DURATION} s. Stop a node now whenever you like.")
    deadline = time.time() + DURATION
    threads = [threading.Thread(target=worker, args=(n, user_id, deadline))
               for n in range(WORKERS)]
    threads.append(threading.Thread(target=health_monitor, args=(deadline,)))
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    def count(conn):
        return conn.execute(
            "SELECT count(*) AS total, count(DISTINCT title) AS titles "
            "FROM todos WHERE user_id = %s", (user_id,)).fetchone()

    row = db.run_in_tx(count, idempotent=True)
    lost = len(confirmed) - row["titles"]
    log("----- SUMMARY -----")
    log(f"confirmed by API : {len(confirmed)}")
    log(f"never confirmed  : {len(unconfirmed)}")
    log(f"rows in database : {row['total']}")
    log(f"duplicates       : {row['total'] - row['titles']}")
    passed = not unconfirmed and lost == 0 and row["total"] == row["titles"]
    log("RESULT: PASS" if passed else "RESULT: CHECK THE LOG")


if __name__ == "__main__":
    main()
