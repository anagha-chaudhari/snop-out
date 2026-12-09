# Pipeline runner: fetch -> validate -> transform -> load, with retry and per-page checkpointing.

import logging
import sqlite3
import time
from dataclasses import dataclass
from functools import partial
from typing import Any, Callable

from snopout.connectors.base import BaseConnector
from snopout.db.loader import write_records
from snopout.db.state import finish_run, get_cursor, save_cursor, start_run
from snopout.models import Record
from snopout.pipeline.retry import with_retry
from snopout.pipeline.validate import validate_record

logger = logging.getLogger(__name__)

MAX_PAGES = 10_000  # a connector that never returns next_cursor=None must not loop forever


@dataclass
class SyncResult:
    run_id: int
    status: str 
    pages: int
    rows_loaded: int
    rows_skipped: int
    error: str | None


def _to_records(connector: BaseConnector, items: list[dict[str, Any]]) -> tuple[list[Record], int]:
    # A bad item is skipped and counted: one malformed item must not block the page.
    records: list[Record] = []
    skipped = 0
    for raw in items:
        try:
            record = connector.transform(raw)
            problem = validate_record(record)
        except (KeyError, TypeError, ValueError) as exc:
            problem = f"transform failed: {exc!r}"
        if problem:
            skipped += 1
            logger.warning("skipping %s item: %s", connector.name, problem)
        else:
            records.append(record)
    return records, skipped


def run_sync(
    conn: sqlite3.Connection,
    connector: BaseConnector,
    resume: bool = True,
    max_pages: int = MAX_PAGES,
    sleep: Callable[[float], None] = time.sleep,
) -> SyncResult:
    run_id = start_run(conn, connector.name)
    pages = loaded = skipped = 0
    try:
        connector.authenticate()
        cursor = get_cursor(conn, connector.name) if resume else None
        while True:
            if pages >= max_pages:
                raise RuntimeError(f"exceeded {max_pages} pages")
            items, next_cursor = with_retry(partial(connector.fetch_page, cursor), sleep=sleep)
            records, bad = _to_records(connector, items)

            # Data and cursor commit together or not at all.
            with conn:
                write_records(conn, records)
                save_cursor(conn, connector.name, next_cursor)

            pages += 1
            loaded += len(records)
            skipped += bad
            if next_cursor is None:
                break
            cursor = next_cursor
    except Exception as exc:
        # Fault isolation: a failing connector is recorded, not propagated to the caller.
        logger.error("sync failed for %s: %s", connector.name, exc, exc_info=not hasattr(exc, "retryable"))
        finish_run(conn, run_id, "failed", loaded, str(exc)[:500])
        return SyncResult(run_id, "failed", pages, loaded, skipped, str(exc))

    finish_run(conn, run_id, "success", loaded)
    return SyncResult(run_id, "success", pages, loaded, skipped, None)


if __name__ == "__main__":
    from snopout.connectors.errors import error_from_status
    from snopout.connectors.fake import FakeConnector
    from snopout.db.loader import count_records
    from snopout.db.schema import get_connection, init_db

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")

    class FailsOnPage2(FakeConnector):
        def fetch_page(self, cursor):
            if cursor == "2":
                raise error_from_status(401, "boom")  # permanent error: no retry, no waiting
            return super().fetch_page(cursor)

    class BadItems(FakeConnector):
        def transform(self, raw):
            if raw["id"] == 3:
                raise KeyError("title")  # malformed raw item
            if raw["id"] == 4:
                return Record(self.name, "", {}, "2026-11-20T10:00:00")  # empty id
            return super().transform(raw)

    def fresh() -> sqlite3.Connection:
        conn = get_connection(":memory:")
        init_db(conn)
        return conn

    def show(label: str, conn: sqlite3.Connection, r: SyncResult) -> None:
        print(f"{label:<19} status={r.status} pages={r.pages} loaded={r.rows_loaded} skipped={r.rows_skipped} "
              f"rows_in_db={count_records(conn)} cursor={get_cursor(conn, 'fake')}")

    conn = fresh()
    show("1. clean run", conn, run_sync(conn, FakeConnector()))
    show("1. rerun", conn, run_sync(conn, FakeConnector()))

    conn = fresh()
    show("2. fails on page 2", conn, run_sync(conn, FailsOnPage2()))
    show("2. resumed", conn, run_sync(conn, FakeConnector()))
    for row in conn.execute("SELECT id, status, rows_loaded, error FROM runs ORDER BY id"):
        print("  run:", tuple(row))

    conn = fresh()
    show("3. bad items", conn, run_sync(conn, BadItems()))