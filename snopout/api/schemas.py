from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


class RecordOut(BaseModel):
    connector: str
    external_id: str
    payload: dict[str, Any]
    updated_at: str


class RunOut(BaseModel):
    id: int
    connector: str
    started_at: str
    finished_at: str | None
    status: str
    rows_loaded: int
    error: str | None


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=72)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int  # seconds


class SyncRequest(BaseModel):
    connector: Literal["github", "basic_auth", "fake"]
    # owner goes into a URL path, so it is restricted to GitHub's allowed characters.
    owner: str | None = Field(None, pattern=r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}$")
    per_page: int = Field(30, ge=1, le=100)
    total_items: int = Field(25, ge=1, le=1000)
    resume: bool = True

    @model_validator(mode="after")
    def github_needs_owner(self):
        if self.connector == "github" and not self.owner:
            raise ValueError("owner is required for the github connector")
        return self


class SyncOut(BaseModel):
    run_id: int
    status: str
    pages: int
    rows_loaded: int
    rows_skipped: int