from functools import partial

import pytest
import requests
import responses
from responses import matchers

from snopout.connectors.errors import ConnectorError
from snopout.connectors.github import GitHubConnector
from snopout.pipeline.retry import with_retry

URL = 'https://api.github.com/users/psf/repos'
NEXT_LINK = '<https://api.github.com/users/psf/repos?page=2>; rel="next"'
REPO = {
    'id': 123, 'full_name': 'psf/requests', 'language': 'Python',
    'stargazers_count': 5, 'open_issues_count': 2, 'updated_at': '2026-11-01T10:00:00Z',
}


def page(n: int):
    # Asserts the connector really asks for page n with the default page size.
    return matchers.query_param_matcher({'per_page': '30', 'page': str(n)})


@pytest.fixture
def github(monkeypatch):
    monkeypatch.setenv('GITHUB_TOKEN', 'test-token')  # a real .env token must not leak into tests
    connector = GitHubConnector('psf')
    connector.authenticate()
    return connector


@responses.activate
def test_follows_link_header_across_pages(github):
    responses.add(responses.GET, URL, json=[REPO], headers={'Link': NEXT_LINK}, match=[page(1)])
    responses.add(responses.GET, URL, json=[REPO], match=[page(2)])

    _, cursor = github.fetch_page(None)
    assert cursor == '2'
    _, cursor = github.fetch_page(cursor)
    assert cursor is None  # no Link header means no more pages


@responses.activate
def test_sends_bearer_token(github):
    responses.add(responses.GET, URL, json=[])
    github.fetch_page(None)
    assert responses.calls[0].request.headers['Authorization'] == 'Bearer test-token'


@responses.activate
def test_no_token_means_no_auth_header(monkeypatch):
    monkeypatch.delenv('GITHUB_TOKEN', raising=False)
    connector = GitHubConnector('psf')
    connector.authenticate()
    responses.add(responses.GET, URL, json=[])
    connector.fetch_page(None)
    assert 'Authorization' not in responses.calls[0].request.headers


@responses.activate
def test_429_is_retryable(github):
    responses.add(responses.GET, URL, status=429, body='slow down')
    with pytest.raises(ConnectorError) as exc:
        github.fetch_page(None)
    assert exc.value.retryable and exc.value.status_code == 429


@responses.activate
def test_401_is_not_retryable(github):
    responses.add(responses.GET, URL, status=401, json={'message': 'Bad credentials'})
    with pytest.raises(ConnectorError) as exc:
        github.fetch_page(None)
    assert not exc.value.retryable and exc.value.status_code == 401


@responses.activate
def test_timeout_is_retryable(github):
    responses.add(responses.GET, URL, body=requests.Timeout('too slow'))
    with pytest.raises(ConnectorError) as exc:
        github.fetch_page(None)
    assert exc.value.retryable and exc.value.status_code is None  # no response, so no status


@responses.activate
def test_retry_recovers_after_429(github):
    responses.add(responses.GET, URL, status=429)  # served first
    responses.add(responses.GET, URL, json=[REPO])  # served on the second call
    items, _ = with_retry(partial(github.fetch_page, None), sleep=lambda s: None)
    assert len(items) == 1
    assert len(responses.calls) == 2


def test_transform_maps_fields(github):
    record = github.transform(REPO)
    assert (record.connector, record.external_id) == ('github', '123')
    assert record.payload == {'full_name': 'psf/requests', 'language': 'Python', 'stars': 5, 'open_issues': 2}


def test_state_key_includes_owner(github):
    assert github.state_key == 'github:psf'