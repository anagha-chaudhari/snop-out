# Crash-recovery test: 
# kill a real sync process mid-transaction, restart it, verify no loss and no duplicates.

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from scripts.idempotency_experiment import duplicated_keys, snapshot  # reuse the M5 helpers
from snopout.connectors.fake import FakeConnector
from snopout.db.schema import get_connection, init_db
from snopout.db.state import get_cursor

ITEMS = 500
CRASH_AT_PAGE = 100  # FakeConnector serves 2 items per page


def worker(db_path: str, crash_at: int) -> None:
    import snopout.pipeline.runner as runner

    original = runner.save_cursor
    calls = 0

    def save_then_maybe_die(conn, connector, cursor):
        nonlocal calls
        calls += 1
        original(conn, connector, cursor)
        if calls == crash_at:
            os._exit(1)

    runner.save_cursor = save_then_maybe_die
    conn = get_connection(db_path)
    init_db(conn)
    runner.run_sync(conn, FakeConnector(ITEMS))


def run_worker(db_path: Path, crash_at: int) -> int:
    cmd = [sys.executable, "-m", "scripts.crash_recovery", "worker", str(db_path), str(crash_at)]
    return subprocess.run(cmd).returncode


def inspect(db_path: Path) -> dict:
    conn = get_connection(str(db_path))
    try:
        return {
            "rows": conn.execute("SELECT COUNT(*) FROM records").fetchone()[0],
            "cursor": get_cursor(conn, "fake"),
            "dupes": duplicated_keys(conn, "records"),
            "runs": [tuple(r) for r in conn.execute("SELECT id, status, rows_loaded FROM runs ORDER BY id")],
            "data": snapshot(conn),
        }
    finally:
        conn.close()


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "worker":
        worker(sys.argv[2], int(sys.argv[3]))
        sys.exit(0)

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        crashed_db, reference_db = Path(tmp) / "crashed.db", Path(tmp) / "reference.db"

        print(f"items={ITEMS}, crash at page {CRASH_AT_PAGE}")
        code = run_worker(crashed_db, CRASH_AT_PAGE)
        a = inspect(crashed_db)
        print(f"after crash: exit_code={code} rows={a['rows']} cursor={a['cursor']} run_status={a['runs'][0][1]}")

        code = run_worker(crashed_db, 0)  # 0 = never crash
        b = inspect(crashed_db)
        print(f"after resume: exit_code={code} rows={b['rows']} cursor={b['cursor']} duplicated_keys={b['dupes']}")

        run_worker(reference_db, 0)
        print("content identical to an uncrashed run:", b["data"] == inspect(reference_db)["data"])
        print("runs:", b["runs"])