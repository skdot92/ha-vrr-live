"""End-to-end tests against the real efa.vrr.de API (needs network)."""

from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.vrr_live.const import DOMAIN

@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


async def test_config_flow(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"query": "Essen Hbf"}
    )
    assert result["step_id"] == "stop", result
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"stop_id": "de:05113:9289"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Essen, Hauptbahnhof"
    await hass.async_block_till_done()

    states = hass.states.async_all("sensor")
    assert len(states) == 1
    state = states[0]
    print(state.entity_id, state.state, state.attributes["departures"][:2])
    assert state.entity_id == "sensor.essen_hauptbahnhof_departures"
    assert len(state.attributes["departures"]) == 6
    assert int(state.state) >= 0


async def test_filters(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Essen Hbf",
        data={"stop_id": "de:05113:9289", "stop_name": "Essen Hbf"},
        options={"number": 4, "products": ["tram", "ubahn"], "offset": 3},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("sensor.essen_hbf_departures")
    deps = state.attributes["departures"]
    print([(d["line"], d["destination"], d["minutes"], d["platform"]) for d in deps])
    assert 0 < len(deps) <= 4
    assert all(d["product"] in ("tram", "ubahn") for d in deps)
    assert all(d["minutes"] >= 3 for d in deps)

    # options flow round-trip triggers reload with new filters
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"number": 3, "products": [], "lines": "U11", "destinations": "", "platforms": "",
         "offset": 0, "hide_cancelled": True, "scan_interval": 60},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    deps = hass.states.get("sensor.essen_hbf_departures").attributes["departures"]
    print([(d["line"], d["destination"], d["minutes"]) for d in deps])
    assert deps and all(d["line"] == "U11" for d in deps)


async def test_bus_stop_platform_filter(hass: HomeAssistant) -> None:
    """Bus bays come as '02'; filtering by '2' must still match."""
    from custom_components.vrr_live.coordinator import norm_platform

    assert norm_platform("Steig 02") == norm_platform("Gleis 2") == norm_platform("2") == "2"

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Buer Rathaus",
        data={"stop_id": "de:05513:4662", "stop_name": "Buer Rathaus"},
        options={"number": 5, "products": ["bus"]},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    deps = hass.states.get("sensor.buer_rathaus_departures").attributes["departures"]
    print([(d["line"], d["destination"], d["platform"], d["minutes"]) for d in deps])
    assert deps and all(d["product"] == "bus" for d in deps)
