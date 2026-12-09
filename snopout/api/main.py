import json
import sqlite3
import threading
from contextlib import asynccontextmanager
from typing import Iterator

from fastapi import Depends, FastAPI, HTTPException, Query

from snopout.api.auth import authenticate_user, create_access_token, get_current_user, require_role
from snopout.api.schemas import LoginRequest, RecordOut, RunOut, SyncOut, SyncRequest, TokenOut
from snopout.config import get_db_path, get_jwt_expire_minutes, get_jwt_secret
from snopout.connectors.base import BaseConnector
from snopout.connectors.registry import create_connector
from snopout.db.schema import get_connection, init_db
from snopout.pipeline.runner import run_sync


@asynccontextmanager
async def lifespan(app: FastAPI):
    get_jwt_secret()  # refuse to start without a valid secret
    conn = get_connection(get_db_path())
    init_db(conn)
    conn.close()
    yield


app = FastAPI(title="Snopout", version="0.2.0", lifespan=lifespan)

_active: set[str] = set()  # sources with a sync running in this process
_active_lock = threading.Lock()


def get_db() -> Iterator[sqlite3.Connection]:
    # One connection per request, never shared between requests.
    conn = get_connection(get_db_path(), check_same_thread=False)
    try:
        yield conn
    finally:
        conn.close()


def build_connector(req: SyncRequest) -> BaseConnector:
    # Credentials and limits come from the server: clients never send secrets.
    if req.connector == "github":
        return create_connector("github", owner=req.owner, per_page=req.per_page)
    if req.connector == "basic_auth":
        return create_connector("basic_auth", username="user", password="pass")  # httpbin's public demo credentials
    return create_connector("fake", total_items=req.total_items)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}  # public on purpose: monitors call it without credentials


@app.post("/auth/login", response_model=TokenOut)
def login(body: LoginRequest, conn: sqlite3.Connection = Depends(get_db)) -> TokenOut:
    user = authenticate_user(conn, body.username, body.password)
    if user is None:
        # Same message for unknown user and wrong password: do not reveal which usernames exist.
        raise HTTPException(401, "Invalid username or password", headers={"WWW-Authenticate": "Bearer"})
    token = create_access_token(user.username, user.role)
    return TokenOut(access_token=token, expires_in=get_jwt_expire_minutes() * 60)


@app.get("/records", dependencies=[Depends(get_current_user)])
def list_records(
    connector: str | None = None,
    limit: int = Query(50, ge=1, le=200),  # a client can never request unbounded rows
    offset: int = Query(0, ge=0),
    conn: sqlite3.Connection = Depends(get_db),
) -> list[RecordOut]:
    rows = conn.execute(
        "SELECT connector, external_id, payload, updated_at FROM records "
        "WHERE (? IS NULL OR connector = ?) ORDER BY id LIMIT ? OFFSET ?",
        (connector, connector, limit, offset),
    ).fetchall()
    return [RecordOut(**{**dict(r), "payload": json.loads(r["payload"])}) for r in rows]


@app.get("/runs", dependencies=[Depends(get_current_user)])
def list_runs(
    limit: int = Query(20, ge=1, le=100),
    conn: sqlite3.Connection = Depends(get_db),
) -> list[RunOut]:
    rows = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [RunOut(**dict(r)) for r in rows]


@app.post("/sync", dependencies=[Depends(require_role("admin"))])
def sync(req: SyncRequest, conn: sqlite3.Connection = Depends(get_db)) -> SyncOut:
    connector = build_connector(req)
    key = connector.state_key
    with _active_lock:
        if key in _active:
            raise HTTPException(409, f"a sync for {key} is already running")
        _active.add(key)
    try:
        result = run_sync(conn, connector, resume=req.resume)
    finally:
        with _active_lock:
            _active.discard(key)
    if result.status == "failed":
        # The source failed, not this API: 502 Bad Gateway. The run is logged in /runs.
        raise HTTPException(502, {"run_id": result.run_id, "error": result.error})
    return SyncOut(run_id=result.run_id, status=result.status, pages=result.pages,
                   rows_loaded=result.rows_loaded, rows_skipped=result.rows_skipped)