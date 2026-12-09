# Run history (runs table) and sync progress (sync_state table).

import sqlite3
from datetime import datetime, timezone


def utc_now() -> str:
    # ISO 8601 in UTC: sorts correctly as text and does not depend on server timezone.
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def start_run(conn: sqlite3.Connection, connector: str) -> int:
    # Logged as 'running' before any work, so a crash leaves a trace.
    # Commits on its own: the log must survive even if the sync fails.
    with conn:
        cur = conn.execute(
            "INSERT INTO runs (connector, started_at, status) VALUES (?, ?, 'running')",
            (connector, utc_now()),
        )
    return cur.lastrowid


def finish_run(
    conn: sqlite3.Connection, run_id: int, status: str, rows_loaded: int, error: str | None = None
) -> None:
    with conn:
        conn.execute(
            "UPDATE runs SET finished_at = ?, status = ?, rows_loaded = ?, error = ? WHERE id = ?",
            (utc_now(), status, rows_loaded, error, run_id),
        )


def get_cursor(conn: sqlite3.Connection, connector: str) -> str | None:
    # None means this connector has never synced: start from the beginning.
    row = conn.execute("SELECT cursor FROM sync_state WHERE connector = ?", (connector,)).fetchone()
    return row["cursor"] if row else None


def save_cursor(conn: sqlite3.Connection, connector: str, cursor: str | None) -> None:
    # No commit here: the runner saves this in the same transaction as the page's data,
    # so the cursor can never get ahead of the data.
    conn.execute(
        "INSERT INTO sync_state (connector, cursor, last_success_at) VALUES (?, ?, ?) "
        "ON CONFLICT (connector) DO UPDATE SET "
        "cursor = excluded.cursor, last_success_at = excluded.last_success_at",
        (connector, cursor, utc_now()),
    )


if __name__ == "__main__":
    from snopout.db.schema import get_connection, init_db

    conn = get_connection(":memory:")
    init_db(conn)

    print("cursor before any sync:", get_cursor(conn, "github"))

    run_id = start_run(conn, "github")
    row = conn.execute("SELECT status, finished_at FROM runs WHERE id = ?", (run_id,)).fetchone()
    print("run", run_id, "->", row["status"], "| finished_at =", row["finished_at"])

    with conn:
        save_cursor(conn, "github", "3")
    print("cursor after committing '3':", get_cursor(conn, "github"))

    save_cursor(conn, "github", "4")  # deliberately not committed
    print("inside the open transaction:", get_cursor(conn, "github"))
    conn.rollback()
    print("after rollback:", get_cursor(conn, "github"))

    finish_run(conn, run_id, "success", 500)
    failed_id = start_run(conn, "github")
    finish_run(conn, failed_id, "failed", 0, "HTTP 503 (retryable): injected failure")
    for r in conn.execute("SELECT id, status, rows_loaded, error FROM runs ORDER BY id"):
        print(tuple(r))