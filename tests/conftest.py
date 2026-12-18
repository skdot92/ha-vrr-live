"""Shared fixtures.

Default tests are offline: ``VrrClient._get`` is replaced by recorded EFA
responses from ``tests/fixtures``. Tests marked ``live`` talk to efa.vrr.de.
"""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import socket
from unittest.mock import patch

import aiohttp
import pytest
import pytest_socket
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.vrr_live.const import DOMAIN

FIXTURES = Path(__file__).parent / "fixtures"


def load(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text())


GRUND = "de:05914:2040"
DEST = load("sf_ruettenscheider")["response"]["locations"][0]["id"]


def commute_entry(destination: str = DEST, **options) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="Grundschötteler Str. → Rüttenscheider Str. 1",
        version=1,
        minor_version=2,
        data={
            "kind": "commute",
            "origin_id": GRUND,
            "origin_name": "Hagen, Grundschötteler Str.",
            "origin_type": "stop",
            "destination_id": destination,
            "destination_name": "Essen, Rüttenscheider Str. 1",
            "destination_type": "address",
        },
        options=options,
        unique_id=f"commute:{GRUND}→{destination}",
    )


async def setup_entry(hass, entry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def start_flow(hass, choice: str) -> dict:
    """Open the config flow and pick a menu entry."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.MENU
    assert result["menu_options"] == ["stop_search", "commute_origin"]
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": choice}
    )


DM = {
    "de:05113:9289": "dm_essen_hbf",
    "de:05914:2040": "dm_grundschoetteler",
    "de:05513:4662": "dm_buer_rathaus",
}
SF = {
    "essen hbf": "sf_essen_hbf",
    "grundschötteler str": "sf_grundschoetteler",
    "essen rüttenscheider straße 1": "sf_ruettenscheider",
}


class FakeEfa:
    """Routes requests to fixtures and records them."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.fail: Exception | None = None

    async def __call__(self, client, endpoint: str, params: dict) -> dict:
        self.calls.append((endpoint, dict(params)))
        if self.fail:
            raise self.fail
        if endpoint == "XML_DM_REQUEST":
            data = load(DM.get(params["name_dm"], "dm_invalid"))["response"]
            return _apply_server_filters(data, params)
        if endpoint == "XML_TRIP_REQUEST2":
            known = load("sf_ruettenscheider")["response"]["locations"][0]["id"]
            if params["name_destination"] == known:
                return load("trip_grund_ruettenscheider")["response"]
            return load("trip_ambiguous")["response"]
        return load(SF.get(params["name_sf"].lower(), "dm_invalid"))["response"]

    def dm_calls(self) -> list[dict]:
        return [p for e, p in self.calls if e == "XML_DM_REQUEST"]


def _apply_server_filters(data: dict, params: dict) -> dict:
    """Mimic includedMeans/inclMOT_x and limit like the real EFA does."""
    events = data.get("stopEvents") or []
    mots = {int(k.split("_")[1]) for k in params if k.startswith("inclMOT_")}
    if mots:
        events = [e for e in events if e["transportation"]["product"]["class"] in mots]
    return {**data, "stopEvents": events[: int(params.get("limit", 40))]}


@pytest.fixture
def efa():
    fake = FakeEfa()

    async def _get(self, endpoint, params):
        return await fake(self, endpoint, params)

    with patch("custom_components.vrr_live.api.VrrClient._get", _get):
        yield fake


@pytest.fixture
def at_fixture_time(freezer):
    """Freeze time to when the Essen Hbf fixture was recorded."""
    freezer.move_to(datetime.fromisoformat(load("dm_essen_hbf")["fetched_at"]))
    return freezer


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


# --- live tests ----------------------------------------------------------------


def pytest_configure(config):
    config.addinivalue_line("markers", "live: talks to the real efa.vrr.de API")


@pytest.hookimpl(trylast=True)
def pytest_runtest_setup(item):
    """The HA plugin locks sockets to 127.0.0.1; open them for live tests only."""
    if item.get_closest_marker("live"):
        pytest_socket.enable_socket()
        socket.socket.connect = pytest_socket._true_connect


@pytest.fixture
async def real_session():
    """A real aiohttp session (the HA test harness mocks DNS)."""
    session = aiohttp.ClientSession(
        connector=aiohttp.TCPConnector(resolver=aiohttp.ThreadedResolver())
    )
    with (
        patch("custom_components.vrr_live.coordinator.async_get_clientsession", return_value=session),
        patch("custom_components.vrr_live.config_flow.async_get_clientsession", return_value=session),
    ):
        yield session
    await session.close()
