import pytest

from snopout.db.schema import get_connection, init_db
from snopout.models import Record


@pytest.fixture
def conn():
    connection = get_connection(":memory:")
    init_db(connection)
    yield connection
    connection.close()  # runs after the test, even if it failed


@pytest.fixture
def make_record():
    # Factory fixture: builds a valid Record, with any field overridden per test.
    def _make(external_id: str = "1", **overrides) -> Record:
        data = {"connector": "fake", "external_id": external_id, "payload": {"n": 1}, "updated_at": "2026-11-01T10:00:00Z"}
        data.update(overrides)
        return Record(**data)

    return _make