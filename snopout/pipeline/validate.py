# Validates Records before loading. 
# Each connector's transform() can still emit bad values.

from dataclasses import asdict, replace
from datetime import datetime

from pydantic import BaseModel, Field, ValidationError, field_validator

from snopout.models import Record


class RecordSchema(BaseModel):
    connector: str = Field(min_length=1)
    external_id: str = Field(min_length=1)  # empty id would collapse many items into one row
    payload: dict
    updated_at: str

    @field_validator("updated_at")
    @classmethod
    def must_be_iso(cls, value: str) -> str:
        # Python 3.11+ parses the trailing 'Z' that GitHub uses.
        datetime.fromisoformat(value)
        return value


def validate_record(record: Record) -> str | None:
    # Returns None when valid, otherwise a short message for the log.
    try:
        RecordSchema.model_validate(asdict(record))
    except ValidationError as exc:
        return "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
    return None


if __name__ == "__main__":
    good = Record("github", "1", {"stars": 5}, "2026-11-01T10:00:00Z")
    cases = {
        "valid": good,
        "empty external_id": replace(good, external_id=""),
        "bad date": replace(good, updated_at="yesterday"),
        "payload not a dict": replace(good, payload=[1, 2]),
        "missing date": replace(good, updated_at=None),
    }
    for label, record in cases.items():
        print(f"{label:20} -> {validate_record(record) or 'ok'}")