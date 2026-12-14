import logging
import os
import random
import time

import psycopg
from psycopg.rows import dict_row

HOST = os.getenv("CRDB_HOST", "localhost")
PORTS = [int(p) for p in os.getenv("CRDB_PORTS", "26257,26258,26259").split(",")]
DBNAME = os.getenv("CRDB_DB", "todo_app")

# Retry settings for serialization failures (SQLSTATE 40001).
MAX_RETRIES = int(os.getenv("CRDB_MAX_RETRIES", "5"))  # retries after the 1st attempt
BASE_DELAY = float(os.getenv("CRDB_RETRY_BASE_DELAY", "0.05"))  # seconds
MAX_JITTER = 0.05  # seconds

# Retry settings for lost connections / node failure (Member 5).
CONN_MAX_RETRIES = int(os.getenv("CRDB_CONN_MAX_RETRIES", "5"))
CONN_MAX_DELAY = 1.0  # seconds

# Child of uvicorn's error logger, so messages appear in the uvicorn console.
logger = logging.getLogger("uvicorn.error.db_retry")


def get_conn():
    """Open a connection to the cluster.

    libpq (used by psycopg) tries the hosts in the order given, so we shuffle
    them for every new connection. This spreads the load over all nodes, and
    if one node is down the driver simply moves on to the next host.
    """
    ports = PORTS[:]
    random.shuffle(ports)
    conninfo = (
        f"host={','.join([HOST] * len(ports))} "
        f"port={','.join(str(p) for p in ports)} "
        f"dbname={DBNAME} user=root sslmode=disable connect_timeout=5"
    )
    return psycopg.connect(conninfo, row_factory=dict_row)


def run_in_tx(fn, max_retries=None, base_delay=None, idempotent=False):
    """Run fn(conn) inside ONE transaction and return its result.

    - Commits when fn returns, rolls back if fn raises.
    - On a serialization failure (40001), raised by a statement or by COMMIT,
      the whole transaction is rolled back and re-run with exponential backoff
      and jitter. After max_retries retries the error is re-raised.
    - On a connection error (node failure) the transaction is re-run on a new
      connection. If the error happens during COMMIT we do not know whether it
      was applied, so it is re-run only when idempotent=True.
    - All other errors (unique / foreign key / check violations) are raised
      immediately.
    - fn must NOT raise HTTP errors and must have no side effects outside the
      database, so that the whole function can be safely re-run.
    """
    max_retries = MAX_RETRIES if max_retries is None else max_retries
    base_delay = BASE_DELAY if base_delay is None else base_delay

    attempt = 0
    conn_attempt = 0
    while True:
        # A fresh connection per attempt (it may land on a different node).
        conn = None
        committing = False
        try:
            conn = get_conn()
            with conn:  # commit on success, rollback on error
                result = fn(conn)
                committing = True  # leaving the block sends COMMIT
            if attempt or conn_attempt:
                logger.warning(
                    "Transaction succeeded after %d retries", attempt + conn_attempt
                )
            return result
        except psycopg.errors.SerializationFailure as exc:
            if attempt >= max_retries:
                logger.error(
                    "Serialization failure (40001): giving up after %d retries", attempt
                )
                raise  # an OperationalError, so the API answers 503
            delay = base_delay * (2 ** attempt) + random.uniform(0, MAX_JITTER)
            attempt += 1
            logger.warning(
                "Serialization failure (40001): retry %d/%d in %.3f s (%s)",
                attempt, max_retries, delay, exc.diag.message_primary or exc,
            )
        except psycopg.OperationalError as exc:
            # Must stay AFTER SerializationFailure (a subclass of OperationalError).
            if (committing and not idempotent) or conn_attempt >= CONN_MAX_RETRIES:
                logger.error("Connection error, not retrying: %s", exc)
                raise  # the API answers 503
            delay = min(BASE_DELAY * (2 ** conn_attempt), CONN_MAX_DELAY)
            delay += random.uniform(0, MAX_JITTER)
            conn_attempt += 1
            logger.warning(
                "Connection error: reconnect %d/%d in %.3f s (%s)",
                conn_attempt, CONN_MAX_RETRIES, delay, str(exc).strip()[:150],
            )
        finally:
            # "with conn" does not close the connection if COMMIT itself fails.
            if conn is not None:
                conn.close()
        time.sleep(delay)  # sleep only after the connection is closed