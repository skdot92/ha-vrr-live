"""Give the integration a real network session (the HA test harness blocks DNS)."""

from unittest.mock import patch

import aiohttp
import socket

import pytest
import pytest_socket


@pytest.fixture(autouse=True)
async def real_session():
    session = aiohttp.ClientSession(
        connector=aiohttp.TCPConnector(resolver=aiohttp.ThreadedResolver())
    )
    with (
        patch("custom_components.vrr_live.coordinator.async_get_clientsession", return_value=session),
        patch("custom_components.vrr_live.config_flow.async_get_clientsession", return_value=session),
    ):
        yield session
    await session.close()


@pytest.hookimpl(trylast=True)
def pytest_runtest_setup():
    """Runs after the HA plugin locked sockets to 127.0.0.1 – these tests are live."""
    pytest_socket.enable_socket()
    socket.socket.connect = pytest_socket._true_connect
