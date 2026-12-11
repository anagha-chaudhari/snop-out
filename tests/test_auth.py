# basic auth

import pytest
import responses

from snopout.connectors.basic_auth import BasicAuthConnector
from snopout.connectors.errors import ConnectorError

URL = 'https://httpbin.org/basic-auth/user/pass'


@responses.activate
def test_sends_basic_header_and_returns_a_single_page():
    responses.add(responses.GET, URL, json={'authenticated': True, 'user': 'user'})
    connector = BasicAuthConnector('user', 'pass')
    connector.authenticate()

    items, cursor = connector.fetch_page(None)

    assert items == [{'authenticated': True, 'user': 'user'}]
    assert cursor is None
    assert responses.calls[0].request.headers['Authorization'] == 'Basic dXNlcjpwYXNz'  # base64 of user:pass


@responses.activate
def test_wrong_password_is_not_retryable():
    responses.add(responses.GET, URL, status=401)
    connector = BasicAuthConnector('user', 'wrong')
    connector.authenticate()
    with pytest.raises(ConnectorError) as exc:
        connector.fetch_page(None)
    assert not exc.value.retryable