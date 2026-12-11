import pytest

from snopout.pipeline.validate import validate_record


def test_valid_record_passes(make_record):
    assert validate_record(make_record()) is None


@pytest.mark.parametrize(
    "overrides, field",
    [({"external_id": ""}, "external_id"),
        ({"updated_at": "yesterday"}, "updated_at"),
        ({"updated_at": None}, "updated_at"),
        ({"payload": [1, 2]}, "payload"),
        
        ],
)
def test_invalid_record_is_reported(make_record, overrides, field):
    message = validate_record(make_record(**overrides))
    assert message is not None and field in message