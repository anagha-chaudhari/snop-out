from snopout.connectors.errors import error_from_status
from snopout.connectors.fake import FakeConnector
from snopout.db.loader import count_records
from snopout.db.state import get_cursor
from snopout.models import Record
from snopout.pipeline.runner import run_sync


class FailsOnPage2(FakeConnector):
    def fetch_page(self, cursor):
        if cursor == "2":
            raise error_from_status(401, "boom")  # permanent: no retry, no waiting
        return super().fetch_page(cursor)


class BadItems(FakeConnector):
    def transform(self, raw):
        if raw["id"] == 3:
            raise KeyError("title")  # malformed raw item
        if raw["id"] == 4:
            return Record(self.name, "", {}, "2026-11-20T10:00:00")  # empty id fails validation
        return super().transform(raw)


def test_clean_sync_loads_everything(conn):
    result = run_sync(conn, FakeConnector(5))
    assert (result.status, result.rows_loaded, count_records(conn)) == ("success", 5, 5)


def test_failure_is_recorded_and_checkpoint_kept(conn):
    result = run_sync(conn, FailsOnPage2(5))
    assert result.status == "failed"
    assert count_records(conn) == 2  # page 1 was saved
    assert get_cursor(conn, "fake") == "2"
    assert conn.execute("SELECT status FROM runs").fetchone()["status"] == "failed"


def test_resume_after_failure_loads_each_row_once(conn):
    run_sync(conn, FailsOnPage2(5))
    result = run_sync(conn, FakeConnector(5))
    assert result.rows_loaded == 3  # only the remaining items
    assert count_records(conn) == 5  # no duplicates


def test_invalid_items_are_skipped_and_counted(conn):
    result = run_sync(conn, BadItems(5))
    assert (result.rows_loaded, result.rows_skipped) == (3, 2)