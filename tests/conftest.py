import socket
from datetime import UTC, datetime

import pytest

NOW = datetime(2027, 1, 2, 12, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Tests never touch the network: every HTTP call goes through httpx.MockTransport."""
    def guard(*args, **kwargs):
        raise RuntimeError("network access in tests")
    monkeypatch.setattr(socket.socket, "connect", guard)
    monkeypatch.setattr(socket, "create_connection", guard)


@pytest.fixture
def db():
    from db import store
    d = store.connect("sqlite:///:memory:")
    yield d
    d.close()
