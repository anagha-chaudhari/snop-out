# FaultInjector tests

import pytest

from snopout.connectors.errors import ConnectorError
from snopout.connectors.fake import FakeConnector
from snopout.connectors.faulty import FaultInjector


def test_rate_one_always_fails_with_a_retryable_error():
    connector = FaultInjector(FakeConnector(5), failure_rate=1.0)
    with pytest.raises(ConnectorError) as exc:
        connector.fetch_page(None)
    assert exc.value.retryable and exc.value.status_code == 503
    assert (connector.calls, connector.injected) == (1, 1)


def test_rate_zero_passes_through_to_the_inner_connector():
    connector = FaultInjector(FakeConnector(5), failure_rate=0.0)
    items, cursor = connector.fetch_page(None)
    assert len(items) == 2 and cursor == '2'
    assert connector.injected == 0


def test_injected_permanent_error_is_not_retryable():
    connector = FaultInjector(FakeConnector(5), failure_rate=1.0, status_code=401)
    with pytest.raises(ConnectorError) as exc:
        connector.fetch_page(None)
    assert not exc.value.retryable


def test_same_seed_gives_the_same_failure_pattern():
    def pattern(seed: int) -> list[bool]:
        connector = FaultInjector(FakeConnector(5), failure_rate=0.5, seed=seed)
        outcome = []
        for _ in range(20):
            try:
                connector.fetch_page(None)
                outcome.append(False)
            except ConnectorError:
                outcome.append(True)
        return outcome

    assert pattern(7) == pattern(7)  # fixed seed


def test_takes_the_inner_name_and_delegates_the_other_methods():
    inner = FakeConnector(5)
    connector = FaultInjector(inner, failure_rate=0.0)
    connector.authenticate()
    assert connector.name == 'fake' and inner.authenticated
    assert connector.transform({'id': 1, 'title': 'x'}).external_id == '1'