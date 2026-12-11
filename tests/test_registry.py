import pytest

from snopout.connectors.fake import FakeConnector
from snopout.connectors.registry import create_connector, register


def test_creates_connector_by_name_with_options():
    connector = create_connector('fake', total_items=3)
    assert isinstance(connector, FakeConnector)


def test_unknown_name_is_a_clear_error():
    with pytest.raises(ValueError, match='unknown connector'):
        create_connector('slack')


def test_duplicate_registration_is_refused():
    with pytest.raises(ValueError, match='already registered'):
        register('fake', FakeConnector)