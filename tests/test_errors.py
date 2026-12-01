"""Error paths and remaining filters (API failures are simulated)."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.vrr_live.api import VrrApiError
from custom_components.vrr_live.const import DOMAIN


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


async def _start(hass):
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )


async def test_flow_no_stops(hass: HomeAssistant) -> None:
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"query": "qxzvbnmlkj"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"query": "no_stops"}


async def test_flow_cannot_connect(hass: HomeAssistant) -> None:
    result = await _start(hass)
    with patch(
        "custom_components.vrr_live.config_flow.VrrClient.search_stops",
        side_effect=VrrApiError("down"),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"query": "Essen"}
        )
    assert result["errors"] == {"base": "cannot_connect"}


async def test_api_down_retries_setup(hass: HomeAssistant, real_session) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={"stop_id": "de:05113:9289", "stop_name": "x"})
    entry.add_to_hass(hass)
    # Real HTTP error path: unreachable host.
    with patch("custom_components.vrr_live.coordinator.VrrClient.__init__",
               lambda self, session: (setattr(self, "_session", real_session),
                                      setattr(self, "_base", "http://127.0.0.1:9"))[0]):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_destination_and_cancelled_filter(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"stop_id": "de:05113:9289", "stop_name": "Essen Hbf"},
        options={"number": 5, "destinations": "Messe, Bredeney", "hide_cancelled": True},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    deps = hass.states.get("sensor.essen_hbf_departures").attributes["departures"]
    assert deps
    assert all(("Messe" in d["destination"] or "Bredeney" in d["destination"]) for d in deps)
    assert not any(d["cancelled"] for d in deps)
