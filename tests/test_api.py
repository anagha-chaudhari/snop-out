# API and auth tests

import base64
import json
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi.testclient import TestClient

import snopout.api.main as api_main
from snopout.api.auth import create_access_token, hash_password, verify_password
from snopout.api.main import app
from snopout.connectors.errors import error_from_status
from snopout.connectors.fake import FakeConnector
from snopout.db.schema import get_connection

SECRET = 'test-secret-' + 'x' * 40  # at least 32 characters, or the app refuses to start
ADMIN_PW = 'admin-test-password'
VIEWER_PW = 'viewer-test-password'
SYNC_FAKE = {'connector': 'fake', 'total_items': 5}


@pytest.fixture(scope='session')
def hashes(): #bcrypt is slow
    return {'admin': hash_password(ADMIN_PW), 'viewer': hash_password(VIEWER_PW)}


@pytest.fixture
def client(tmp_path, monkeypatch, hashes):
    db = str(tmp_path / 'api_test.db')
    monkeypatch.setenv('SNOPOUT_DB', db)
    monkeypatch.setenv('JWT_SECRET', SECRET)
    monkeypatch.setenv('JWT_EXPIRE_MINUTES', '30')
    with TestClient(app) as test_client:  # startup runs here and creates the tables
        conn = get_connection(db)
        with conn:
            conn.executemany(
                'INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)',
                [('admin', hashes['admin'], 'admin'), ('viewer', hashes['viewer'], 'viewer')],
            )
        conn.close()
        yield test_client


def bearer(token: str) -> dict:
    return {'Authorization': f'Bearer {token}'}


@pytest.fixture
def admin(client):
    return bearer(create_access_token('admin', 'admin'))  # skips bcrypt: login has its own tests


@pytest.fixture
def viewer(client):
    return bearer(create_access_token('viewer', 'viewer'))


def b64(data: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b'=').decode()


def unb64(part: str) -> dict:
    return json.loads(base64.urlsafe_b64decode(part + '=' * (-len(part) % 4)))


# public endpoints and login

def test_health_is_public(client):
    assert client.get('/health').json() == {'status': 'ok'}


def test_login_returns_a_bearer_token(client):
    r = client.post('/auth/login', json={'username': 'admin', 'password': ADMIN_PW})
    assert r.status_code == 200
    body = r.json()
    assert body['token_type'] == 'bearer' and body['expires_in'] == 1800
    assert body['access_token'].count('.') == 2  # header.payload.signature


def test_wrong_password_and_unknown_user_get_the_same_error(client):
    wrong = client.post('/auth/login', json={'username': 'admin', 'password': 'wrong-password'})
    ghost = client.post('/auth/login', json={'username': 'nobody', 'password': 'wrong-password'})
    assert wrong.status_code == ghost.status_code == 401
    assert wrong.json() == ghost.json()  # must not reveal which usernames exist


# authentication: 401 

@pytest.mark.parametrize('method, path, body', [
    ('GET', '/records', None),
    ('GET', '/runs', None),
    ('POST', '/sync', SYNC_FAKE),
])
def test_protected_endpoints_reject_missing_token(client, method, path, body):
    r = client.request(method, path, json=body)
    assert r.status_code == 401
    assert r.headers['www-authenticate'] == 'Bearer'


def test_garbage_token_is_rejected(client):
    assert client.get('/records', headers=bearer('abc.def.ghi')).status_code == 401


def test_expired_token_is_rejected(client):
    expired = create_access_token('admin', 'admin', minutes=-1)
    assert client.get('/records', headers=bearer(expired)).status_code == 401


def test_tampered_token_is_rejected(client, viewer):
    head, payload, signature = viewer['Authorization'].split()[1].split('.')
    claims = unb64(payload)
    claims['role'] = 'admin'  # forge an upgrade but keep the old signature
    forged = f'{head}.{b64(claims)}.{signature}'
    assert client.post('/sync', json=SYNC_FAKE, headers=bearer(forged)).status_code == 401


def test_token_signed_with_another_secret_is_rejected(client):
    exp = datetime.now(timezone.utc) + timedelta(hours=1)
    forged = jwt.encode({'sub': 'admin', 'role': 'admin', 'exp': exp}, 'y' * 40, algorithm='HS256')
    assert client.get('/records', headers=bearer(forged)).status_code == 401


def test_unknown_role_claim_is_rejected(client):
    exp = datetime.now(timezone.utc) + timedelta(hours=1)
    token = jwt.encode({'sub': 'admin', 'role': 'superuser', 'exp': exp}, SECRET, algorithm='HS256')
    assert client.get('/records', headers=bearer(token)).status_code == 401  # valid signature, invalid role


# authorization: 403 

def test_viewer_can_read(client, viewer):
    assert client.get('/records', headers=viewer).status_code == 200
    assert client.get('/runs', headers=viewer).status_code == 200


def test_viewer_cannot_sync(client, viewer):
    assert client.post('/sync', json=SYNC_FAKE, headers=viewer).status_code == 403


# sync end to end

def test_admin_sync_loads_records_and_logs_a_run(client, admin, viewer):
    r = client.post('/sync', json=SYNC_FAKE, headers=admin)
    assert r.status_code == 200
    assert (r.json()['status'], r.json()['rows_loaded']) == ('success', 5)

    records = client.get('/records', headers=viewer).json()
    assert len(records) == 5 and isinstance(records[0]['payload'], dict)

    run = client.get('/runs', headers=viewer).json()[0]
    assert (run['status'], run['rows_loaded']) == ('success', 5)


def test_rerunning_a_sync_creates_no_duplicates(client, admin, viewer):
    client.post('/sync', json=SYNC_FAKE, headers=admin)
    client.post('/sync', json=SYNC_FAKE, headers=admin)
    assert len(client.get('/records', headers=viewer).json()) == 5


def test_records_paging(client, admin, viewer):
    client.post('/sync', json=SYNC_FAKE, headers=admin)
    page = client.get('/records', params={'limit': 2, 'offset': 4}, headers=viewer).json()
    assert [r['external_id'] for r in page] == ['5']


@pytest.mark.parametrize('limit', [0, 500])
def test_records_limit_is_validated(client, viewer, limit):
    assert client.get('/records', params={'limit': limit}, headers=viewer).status_code == 422


@pytest.mark.parametrize('body', [
    {'connector': 'github'},    # owner is required for github
    {'connector': 'github', 'owner': '../x'},     # owner goes into a URL path
    {'connector': 'slack'},    # not a known connector
])
def test_sync_rejects_bad_input(client, admin, body):
    assert client.post('/sync', json=body, headers=admin).status_code == 422


def test_source_failure_returns_502_and_is_logged(client, admin, viewer, monkeypatch):
    class Failing(FakeConnector):
        def fetch_page(self, cursor):
            raise error_from_status(401, 'boom')  # permanent error, so no retry and no waiting

    monkeypatch.setattr(api_main, 'build_connector', lambda req: Failing())
    r = client.post('/sync', json={'connector': 'fake'}, headers=admin)
    assert r.status_code == 502
    assert '401' in r.json()['detail']['error']
    assert client.get('/runs', headers=viewer).json()[0]['status'] == 'failed'


def test_sync_already_running_returns_409(client, admin, monkeypatch):
    monkeypatch.setattr(api_main, '_active', {'fake'})  # pretend a fake sync is in progress
    assert client.post('/sync', json={'connector': 'fake'}, headers=admin).status_code == 409


# password hashing 

def test_hashes_are_salted():
    assert hash_password('same-password-1') != hash_password('same-password-1')


def test_verify_password(hashes):
    assert verify_password(ADMIN_PW, hashes['admin'])
    assert not verify_password('wrong-password', hashes['admin'])


def test_overlong_password_is_rejected(hashes):
    with pytest.raises(ValueError):
        hash_password('x' * 73)  # bcrypt ignores everything past 72 bytes
    assert verify_password('x' * 73, hashes['admin']) is False