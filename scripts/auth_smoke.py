# Smoke test of the auth matrix against a running server. Replaced by pytest in M8.

import base64
import getpass
import json

import requests

from snopout.api.auth import create_access_token


BASE = "http://127.0.0.1:8000"
SYNC_FAKE = {"connector": "fake", "total_items": 25}


def call(method: str, path: str, token: str | None = None, **kwargs) -> requests.Response:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return requests.request(method, BASE + path, headers=headers, timeout=30, **kwargs)


def check(label: str, response: requests.Response, expected: int) -> None:
    mark = "PASS" if response.status_code == expected else "FAIL"
    print(f"{mark} {label:<40} got {response.status_code}, expected {expected}")


def b64(data: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()


def unb64(part: str) -> dict:
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


admin_pw = getpass.getpass("admin password: ")
viewer_pw = getpass.getpass("viewer password: ")

r = call("POST", "/auth/login", json={"username": "admin", "password": admin_pw})
check("login admin", r, 200)
admin = r.json()["access_token"]
viewer = call("POST", "/auth/login", json={"username": "viewer", "password": viewer_pw}).json()["access_token"]

wrong = call("POST", "/auth/login", json={"username": "admin", "password": "wrong-password"})
ghost = call("POST", "/auth/login", json={"username": "nobody", "password": "wrong-password"})
check("login wrong password", wrong, 401)
check("login unknown user", ghost, 401)
print("     same error for both:", wrong.json() == ghost.json())

check("health without token", call("GET", "/health"), 200)
check("records without token", call("GET", "/records"), 401)
check("records with garbage token", call("GET", "/records", token="abc.def.ghi"), 401)
check("records as viewer", call("GET", "/records", viewer, params={"limit": 3}), 200)
check("runs as viewer", call("GET", "/runs", viewer), 200)
check("sync without token", call("POST", "/sync", json=SYNC_FAKE), 401)
check("sync as viewer", call("POST", "/sync", viewer, json=SYNC_FAKE), 403)

r = call("POST", "/sync", admin, json=SYNC_FAKE)
check("sync as admin (fake)", r, 200)
print("    ", r.json())
check("sync github without owner", call("POST", "/sync", admin, json={"connector": "github"}), 422)
check("sync github owner with ../", call("POST", "/sync", admin, json={"connector": "github", "owner": "../x"}), 422)
check("sync unknown connector", call("POST", "/sync", admin, json={"connector": "slack"}), 422)

expired = create_access_token("admin", "admin", minutes=-1)
check("expired token", call("GET", "/records", expired), 401)

head, payload, signature = viewer.split(".")
claims = unb64(payload)
claims["role"] = "admin"
tampered = f"{head}.{b64(claims)}.{signature}"
check("tampered token (viewer -> admin)", call("POST", "/sync", tampered, json=SYNC_FAKE), 401)

print("payload is readable by anyone:", sorted(unb64(payload)))