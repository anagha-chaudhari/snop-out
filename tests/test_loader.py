import sqlite3

import pytest

from snopout.db.loader import count_records, upsert_records


def test_rerun_creates_no_duplicates(conn, make_record):
    batch = [make_record(str(i)) for i in range(10)]
    upsert_records(conn, batch)
    upsert_records(conn, batch)
    assert count_records(conn) == 10


def test_changed_item_is_updated_in_place(conn, make_record):
    upsert_records(conn, [make_record("1", payload={"stars": 1})])
    upsert_records(conn, [make_record("1", payload={"stars": 2})])
    assert count_records(conn) == 1
    assert '"stars": 2' in conn.execute("SELECT payload FROM records").fetchone()["payload"]


def test_bad_page_is_rolled_back_completely(conn, make_record):
    page = [make_record("1"), make_record("2", updated_at=None)]  
    with pytest.raises(sqlite3.IntegrityError):
        upsert_records(conn, page)
    assert count_records(conn) == 0 