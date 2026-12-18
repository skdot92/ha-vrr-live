"""Home Assistant level tests with recorded EFA data (offline, time frozen)."""

from __future__ import annotations

from datetime import datetime, timedelta

from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er

from custom_components.vrr_live.api import VrrApiError
from custom_components.vrr_live.const import DOMAIN

from .conftest import load

HBF = "de:05113:9289"
GRUND = "de:05914:2040"


def _entry(stop: str, title: str, **options) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title=title,
        version=1,
        minor_version=2,
        data={"stop_id": stop, "stop_name": title},
        options={"number": 6, **options},
    )


async def _setup(hass, entry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


# --- config flow -------------------------------------------------------------


async def test_flow_with_direction(hass: HomeAssistant, efa, at_fixture_time) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"query": "Grundschötteler Str"}
    )
    assert result["step_id"] == "stop"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"stop_id": GRUND})
    assert result["step_id"] == "direction"
    options = result["data_schema"].schema["directions"].config["options"]
    assert [o["value"] for o in options] == [f"{GRUND}:0:1", f"{GRUND}:0:2"]
    assert "Gevelsberg Hbf" in options[1]["label"]

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"directions": [f"{GRUND}:0:2"]}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    # Short default name: stop without town + main destination of that side.
    main_dest = options[1]["label"].split("→ ")[1].split(",")[0].split(" (")[0]
    assert result["title"] == f"Grundschötteler Str. → {main_dest}"
    assert result["options"]["directions"] == [f"{GRUND}:0:2"]
    await hass.async_block_till_done()

    # Only departures from that side, and the card gets the direction label.
    state = next(s for s in hass.states.async_all("sensor") if s.entity_id.endswith("departures"))
    assert state.entity_id.startswith("sensor.grundschotteler_str_") and len(state.entity_id) < 60
    deps = state.attributes["departures"]
    assert deps and {d["platform_id"] for d in deps} == {f"{GRUND}:0:2"}
    assert "Gevelsberg Hbf" in state.attributes["direction"]
    assert all(d["direction"] == d["destination"] for d in deps)


async def test_flow_errors(hass: HomeAssistant, efa) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"query": "nix"})
    assert result["errors"] == {"query": "no_stops"}
    efa.fail = VrrApiError("down")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"query": "Essen Hbf"})
    assert result["errors"] == {"base": "cannot_connect"}


async def test_flow_recovers_after_error(hass: HomeAssistant, efa, at_fixture_time) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    efa.fail = VrrApiError("down")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"query": "Essen Hbf"})
    assert result["errors"] == {"base": "cannot_connect"}
    efa.fail = None
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"query": "Essen Hbf"})
    assert result["step_id"] == "stop"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"stop_id": HBF})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["stop_id"] == HBF
    await hass.async_block_till_done()


async def test_flow_direction_step_without_api(hass: HomeAssistant, efa, at_fixture_time) -> None:
    """If the stop sides cannot be loaded, the entry can still be created for all of them."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"query": "Essen Hbf"})
    efa.fail = VrrApiError("down")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"stop_id": HBF})
    assert result["step_id"] == "direction"
    assert result["errors"] == {"base": "cannot_connect"}
    assert "directions" not in result["data_schema"].schema
    efa.fail = None
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == result["data"]["stop_name"]
    assert result["options"]["directions"] == []
    await hass.async_block_till_done()


async def test_flow_refuses_exact_duplicate(hass: HomeAssistant, efa, at_fixture_time) -> None:
    side_1, side_2 = f"{GRUND}:0:1", f"{GRUND}:0:2"
    _entry(GRUND, "Grund", directions=[side_2, side_1]).add_to_hass(hass)

    async def add(directions: list[str]):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"query": "Grundschötteler Str"}
        )
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"stop_id": GRUND})
        return await hass.config_entries.flow.async_configure(
            result["flow_id"], {"directions": directions}
        )

    # Same stop, same sides (any order), same filters: nothing new.
    result = await add([side_1, side_2])
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    # Another side of the same stop is fine.
    result = await add([side_2])
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()


async def test_options_flow_without_api(hass: HomeAssistant, efa, at_fixture_time) -> None:
    """The options form still opens when the VRR is down, and keeps v0.1 line strings."""
    entry = _entry(HBF, "Essen Hbf", lines="U11, 106")
    await _setup(hass, entry)
    efa.fail = VrrApiError("down")
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    schema = result["data_schema"].schema
    lines = next(k for k in schema if k == "lines")
    assert schema[lines].config["options"] == ["U11", "106"]
    assert lines.description["suggested_value"] == ["U11", "106"]


async def test_options_can_be_cleared(hass: HomeAssistant, efa, at_fixture_time) -> None:
    entry = _entry(HBF, "Essen Hbf", lines=["U11"], destinations="Messe")
    await _setup(hass, entry)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    # The frontend omits cleared optional fields entirely.
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"number": 4, "offset": 0, "hide_cancelled": False, "delay_threshold": 5, "scan_interval": 60},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert "lines" not in entry.options and "destinations" not in entry.options
    await hass.async_block_till_done()
    deps = hass.states.get("sensor.essen_hbf_departures").attributes["departures"]
    assert len({d["line"] for d in deps}) > 1


# --- sensors -----------------------------------------------------------------


async def test_sensors(hass: HomeAssistant, efa, at_fixture_time) -> None:
    await _setup(hass, _entry(HBF, "Essen Hbf", products=["ubahn", "tram"], offset=3))
    state = hass.states.get("sensor.essen_hbf_departures")
    deps = state.attributes["departures"]
    assert 0 < len(deps) <= 6
    assert all(d["product"] in ("ubahn", "tram") and d["minutes"] >= 3 for d in deps)
    # No unit/device class -> HA shows text instead of a history graph.
    assert "unit_of_measurement" not in state.attributes
    assert "device_class" not in state.attributes

    # The request asked EFA for U-Bahn/tram only.
    params = efa.dm_calls()[-1]
    assert params["inclMOT_2"] == params["inclMOT_4"] == "on" and "inclMOT_5" not in params

    nxt = hass.states.get("sensor.essen_hbf_next_departure")
    first_running = next(d for d in deps if not d["cancelled"])
    assert datetime.fromisoformat(nxt.state) == datetime.fromisoformat(first_running["time"])
    assert nxt.attributes["line"] == first_running["line"]
    assert int(state.state) == max(first_running["minutes"], 0)

    problem = hass.states.get("binary_sensor.essen_hbf_disruption")
    assert problem is not None
    expected = any(d["cancelled"] or (d["delay"] or 0) >= 5 for d in deps)
    assert (problem.state == STATE_ON) == expected


async def test_state_skips_cancelled(hass: HomeAssistant, efa, at_fixture_time) -> None:
    """Even when cancelled trips are shown, the state points at one that runs."""
    data = load("dm_grundschoetteler")["response"]
    data["stopEvents"][0]["isCancelled"] = True
    first_line_time = data["stopEvents"][0]

    async def _get(self, endpoint, params):
        return data

    from unittest.mock import patch

    with patch("custom_components.vrr_live.api.VrrClient._get", _get):
        await _setup(hass, _entry(GRUND, "Grund", number=10))
    deps = hass.states.get("sensor.grund_departures").attributes["departures"]
    assert any(d["cancelled"] for d in deps)
    nxt = hass.states.get("sensor.grund_next_departure")
    assert nxt.state != first_line_time.get("departureTimeEstimated")
    assert hass.states.get("binary_sensor.grund_disruption").state == STATE_ON


async def test_one_request_per_stop(hass: HomeAssistant, efa, at_fixture_time) -> None:
    await _setup(hass, _entry(GRUND, "Side 1", directions=[f"{GRUND}:0:1"]))
    await _setup(hass, _entry(GRUND, "Side 2", directions=[f"{GRUND}:0:2"]))
    assert len(efa.dm_calls()) == 1
    s1 = hass.states.get("sensor.side_1_departures").attributes["departures"]
    s2 = hass.states.get("sensor.side_2_departures").attributes["departures"]
    assert s1 and s2 and {d["platform_id"] for d in s1} != {d["platform_id"] for d in s2}

    # Next poll after the interval: still one request for both.
    at_fixture_time.tick(timedelta(seconds=90))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(efa.dm_calls()) == 2


async def test_stale_data_kept_then_unavailable(hass: HomeAssistant, efa, at_fixture_time) -> None:
    await _setup(hass, _entry(HBF, "Essen Hbf"))
    efa.fail = VrrApiError("timeout")
    at_fixture_time.tick(timedelta(seconds=90))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.essen_hbf_departures").state != STATE_UNAVAILABLE

    at_fixture_time.tick(timedelta(minutes=20))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.essen_hbf_departures").state == STATE_UNAVAILABLE


async def test_api_down_retries_setup(hass: HomeAssistant, efa) -> None:
    efa.fail = VrrApiError("down")
    entry = _entry(HBF, "Essen Hbf")
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_unknown_stop_retries_setup(hass: HomeAssistant, efa) -> None:
    entry = _entry("de:99999:1", "Gone")
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_unload_releases_coordinator(hass: HomeAssistant, efa, at_fixture_time) -> None:
    entry = _entry(HBF, "Essen Hbf")
    await _setup(hass, entry)
    assert HBF in hass.data[DOMAIN]
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert HBF not in hass.data[DOMAIN]


async def test_migrates_v01_unique_id(hass: HomeAssistant, efa, at_fixture_time) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Essen Hbf",
        version=1,
        minor_version=1,
        data={"stop_id": HBF, "stop_name": "Essen Hbf"},
        options={"number": 6, "lines": "U11, 107", "platforms": "1"},
    )
    entry.add_to_hass(hass)
    reg = er.async_get(hass)
    old = reg.async_get_or_create("sensor", DOMAIN, f"{HBF}_{entry.entry_id}", config_entry=entry)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.minor_version == 2
    assert reg.async_get(old.entity_id).unique_id == f"{entry.entry_id}_departures"
    # v0.1 free-text filters still work.
    deps = hass.states.get(old.entity_id).attributes["departures"]
    assert {d["line"] for d in deps} <= {"U11", "107"}


def test_short_names() -> None:
    from custom_components.vrr_live.config_flow import _short_stop

    assert _short_stop("Wetter (Ruhr), Heilkenstr.") == "Heilkenstr."
    assert _short_stop("Essen, Hauptbahnhof") == "Essen Hauptbahnhof"
    assert _short_stop("Bochum, Rathaus") == "Bochum Rathaus"
    assert _short_stop("Grundschötteler Str.") == "Grundschötteler Str."
