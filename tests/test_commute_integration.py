"""Commute coordinator scheduling, entities and entry setup."""

from __future__ import annotations

from datetime import timedelta

from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.vrr_live.api import ATTRIBUTION, VrrApiError
from custom_components.vrr_live.const import DOMAIN
from custom_components.vrr_live.coordinator import MAX_BACKOFF
from custom_components.vrr_live.commute import CommuteCoordinator, CommuteSettings

from .conftest import DEST, GRUND, commute_entry, setup_entry, start_flow

WINDOW = {
    "window_days": ["0", "1", "2", "3", "4"],
    "window_start": "06:30:00",
    "window_end": "09:00:00",
}


def make(hass, entry, opts) -> CommuteCoordinator:
    entry.add_to_hass(hass)
    return CommuteCoordinator(hass, entry, CommuteSettings.from_options(opts, "stop"))


@pytest.fixture(autouse=True)
def _time(freezer):
    freezer.move_to("2026-12-01T11:40:00Z")


async def test_request_and_base_interval_without_window(hass, efa, freezer):
    coord = make(hass, commute_entry(), {})
    await coord.async_refresh()
    assert len(coord.data.journeys) == 6
    endpoint, params = efa.calls[-1]
    assert endpoint == "XML_TRIP_REQUEST2" and params["calcNumberOfTrips"] == 5
    assert params["itdTime"] == "1243"  # 12:40 Berlin + 3 min access
    assert timedelta(seconds=600) <= coord.update_interval <= timedelta(seconds=615)


async def test_interval_capped_by_last_leave_at(hass, efa, freezer):
    freezer.move_to("2026-12-01T12:15:00Z")  # last known leave_at 12:20
    coord = make(hass, commute_entry(), {})
    await coord.async_refresh()
    assert coord.update_interval == timedelta(minutes=5)
    freezer.move_to("2026-12-01T12:19:30Z")
    await coord.async_refresh()
    assert coord.update_interval == timedelta(seconds=60)  # floor


async def test_all_journeys_past_keeps_base_interval(hass, efa, freezer):
    freezer.move_to("2026-12-01T13:00:00Z")  # every fixture leave_at is already past
    coord = make(hass, commute_entry(), {})
    await coord.async_refresh()
    assert timedelta(seconds=600) <= coord.update_interval <= timedelta(seconds=615)


async def test_interval_in_window(hass, efa, freezer):
    await hass.config.async_set_time_zone("Europe/Berlin")
    freezer.move_to("2026-12-02T06:00:00Z")  # Wed 07:00
    coord = make(hass, commute_entry(), WINDOW)
    await coord.async_refresh()
    assert timedelta(seconds=120) <= coord.update_interval <= timedelta(seconds=135)


@pytest.mark.parametrize(
    "now, idle, expected",
    [
        ("2026-12-01T11:40:00Z", 0, timedelta(hours=17, minutes=50, seconds=5)),
        ("2026-12-01T11:40:00Z", 1800, timedelta(seconds=1800)),
        ("2026-12-02T05:20:00Z", 3600, timedelta(minutes=10, seconds=5)),
    ],
)
async def test_interval_outside_window(hass, efa, freezer, now, idle, expected):
    await hass.config.async_set_time_zone("Europe/Berlin")
    freezer.move_to(now)
    coord = make(hass, commute_entry(), {**WINDOW, "idle_interval": idle})
    await coord.async_refresh()
    jitter = timedelta(seconds=coord._jitter)  # spreads installations at window start
    assert coord.update_interval == min(expected + jitter, timedelta(seconds=idle or 10**9))


async def test_interval_across_dst(hass, efa, freezer):
    await hass.config.async_set_time_zone("Europe/Berlin")
    freezer.move_to("2026-03-28T11:00:00Z")  # Sat 12:00 CET
    coord = make(hass, commute_entry(), WINDOW)
    await coord.async_refresh()
    jitter = timedelta(seconds=coord._jitter)
    assert coord.update_interval == timedelta(hours=41, minutes=30, seconds=5) + jitter


async def test_empty_result_keeps_base_interval(hass, efa, freezer):
    coord = make(hass, commute_entry(destination="de:05113:9289"), {})
    await coord.async_refresh()
    assert coord.last_update_success and coord.data.journeys == []
    assert timedelta(seconds=600) <= coord.update_interval <= timedelta(seconds=615)


async def test_api_error_backs_off_without_window(hass, efa, freezer):
    efa.fail = VrrApiError("down")
    coord = make(hass, commute_entry(), {})
    await coord.async_refresh()
    assert not coord.last_update_success
    assert coord.update_interval == MAX_BACKOFF  # 600 s + jitter, doubled = 1200-1230 s, capped at 900 s


async def test_failure_outside_window_waits_for_window(hass, efa, freezer):
    await hass.config.async_set_time_zone("Europe/Berlin")
    efa.fail = VrrApiError("down")
    coord = make(hass, commute_entry(), WINDOW)
    await coord.async_refresh()
    jitter = timedelta(seconds=coord._jitter)
    assert coord.update_interval == timedelta(hours=17, minutes=50, seconds=5) + jitter
    assert coord._failures == 0  # failures outside the window do not count


def ids(hass, entry):
    return {
        e.translation_key: e.entity_id
        for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    }


async def tick(hass, freezer, when):
    freezer.move_to(when)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def test_commute_entities(hass, efa, freezer):
    freezer.move_to("2026-12-01T11:40:00Z")
    entry = commute_entry()
    await setup_entry(hass, entry)
    e = ids(hass, entry)
    assert set(e) == {"leave_at", "arrival", "duration", "leave_now", "disruption"}
    leave = hass.states.get(e["leave_at"])
    assert leave.state == "2026-12-01T11:50:00+00:00"
    assert leave.attributes["summary"] == "542 → RB40 → RE1 → 107"
    # 11:53 pair deduplicated (13:24 beats 13:33); 12:23 pair likewise → 2 connections
    assert [c["departure"] for c in leave.attributes["connections"]] == [
        "2026-12-01T11:53:00+00:00",
        "2026-12-01T12:23:00+00:00",
    ]
    assert leave.attributes["access_time"] == 3 and leave.attributes["attribution"] == ATTRIBUTION
    assert hass.states.get(e["arrival"]).state == "2026-12-01T13:24:00+00:00"
    assert hass.states.get(e["duration"]).state == "91"
    assert hass.states.get(e["leave_now"]).state == "off"
    assert hass.states.get(e["disruption"]).state == "off"

    await tick(hass, freezer, "2026-12-01T11:48:30Z")
    assert hass.states.get(e["leave_now"]).state == "on"
    await tick(hass, freezer, "2026-12-01T11:50:30Z")
    assert hass.states.get(e["leave_at"]).state == "2026-12-01T12:20:00+00:00"  # jumped
    assert hass.states.get(e["arrival"]).state == "2026-12-01T13:44:00+00:00"  # earliest of the 12:23 pair
    assert hass.states.get(e["leave_now"]).state == "off"


async def test_leave_now_off_outside_window(hass, efa, freezer):
    await hass.config.async_set_time_zone("Europe/Berlin")
    freezer.move_to("2026-12-01T11:48:30Z")  # Tue 12:48:30 Berlin, outside 06:30-09:00
    entry = commute_entry(**WINDOW)
    await setup_entry(hass, entry)
    e = ids(hass, entry)
    assert hass.states.get(e["leave_at"]).state == "2026-12-01T11:50:00+00:00"
    assert hass.states.get(e["leave_now"]).state == "off"


async def test_commute_setup_retry(hass, efa, freezer):
    freezer.move_to("2026-12-01T11:40:00Z")
    efa.fail = VrrApiError("down")
    entry = commute_entry()
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_commute_unload(hass, efa, freezer):
    freezer.move_to("2026-12-01T11:40:00Z")
    entry = commute_entry()
    await setup_entry(hass, entry)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED


# --- config flow ---------------------------------------------------------------


async def configure(hass, r, data):
    return await hass.config_entries.flow.async_configure(r["flow_id"], data)


async def test_commute_flow(hass, efa, freezer):
    freezer.move_to("2026-12-01T11:40:00Z")
    r = await start_flow(hass, "commute_origin")
    r = await configure(hass, r, {"query": "Grundschötteler Str"})
    assert r["step_id"] == "commute_origin_pick"
    opts = r["data_schema"].schema["location"].config["options"]
    assert opts[0] == {"value": GRUND, "label": "Hagen, Grundschötteler Str. · Stop"}
    assert all(" · Street" not in o["label"] for o in opts)  # street filtered for origin
    r = await configure(hass, r, {"location": GRUND})
    r = await configure(hass, r, {"query": "Essen Rüttenscheider Straße 1"})
    r = await configure(hass, r, {"location": DEST})
    assert r["step_id"] == "commute_name"
    r = await configure(hass, r, {})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    assert r["title"] == "Grundschötteler Str. → Rüttenscheider Str. 1"
    assert r["data"]["kind"] == "commute" and r["data"]["destination_type"] == "address"
    assert r["options"] == {"access_time": 3}


async def test_commute_flow_errors(hass, efa):
    r = await start_flow(hass, "commute_origin")
    assert (await configure(hass, r, {"query": "nix"}))["errors"] == {"query": "no_locations"}
    efa.fail = VrrApiError("down")
    assert (await configure(hass, r, {"query": "Essen Hbf"}))["errors"] == {"base": "cannot_connect"}
    efa.fail = None
    r = await configure(hass, r, {"query": "Grundschötteler Str"})
    r = await configure(hass, r, {"location": GRUND})
    r = await configure(hass, r, {"query": "Grundschötteler Str"})
    r = await configure(hass, r, {"location": GRUND})
    assert r["errors"] == {"base": "same_location"}


async def test_commute_flow_duplicate(hass, efa):
    commute_entry().add_to_hass(hass)
    r = await start_flow(hass, "commute_origin")
    for data in (
        {"query": "Grundschötteler Str"},
        {"location": GRUND},
        {"query": "Essen Rüttenscheider Straße 1"},
        {"location": DEST},
    ):
        r = await configure(hass, r, data)
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "already_configured"


async def test_commute_options(hass, efa, freezer):
    freezer.move_to("2026-12-01T11:40:00Z")
    entry = commute_entry(access_time=3)
    await setup_entry(hass, entry)
    r = await hass.config_entries.options.async_init(entry.entry_id)
    assert "window_days" in r["data_schema"].schema and "number" not in r["data_schema"].schema
    base = {"access_time": 5, "connections": 3, "lead_time": 2, "delay_threshold": 5, "scan_interval": 120, "idle_interval": 0}
    r2 = await hass.config_entries.options.async_configure(r["flow_id"], {**base, "window_days": ["0"]})
    assert r2["errors"] == {"base": "incomplete_window"}
    r2 = await hass.config_entries.options.async_configure(r["flow_id"], {**base, "idle_interval": 100})
    assert r2["errors"] == {"idle_interval": "idle_too_short"}
    r2 = await hass.config_entries.options.async_configure(r["flow_id"], {**base, "window_days": []})
    assert r2["type"] is FlowResultType.CREATE_ENTRY and entry.options["access_time"] == 5
    await hass.async_block_till_done()
    assert hass.states.get(ids(hass, entry)["leave_at"]).state == "2026-12-01T11:48:00+00:00"  # reloaded, access 5


async def test_stop_entry_keeps_stop_options(hass, efa, at_fixture_time):
    entry = MockConfigEntry(
        domain=DOMAIN, title="Essen Hbf", version=1, minor_version=2,
        data={"stop_id": "de:05113:9289", "stop_name": "Essen Hbf"}, options={"number": 6},
    )
    await setup_entry(hass, entry)
    r = await hass.config_entries.options.async_init(entry.entry_id)
    assert "number" in r["data_schema"].schema and "window_days" not in r["data_schema"].schema


async def test_entities_stay_available_after_one_failed_poll(hass, efa, freezer):
    """A single error between minutes-apart polls must not drop catchable trips."""
    freezer.move_to("2026-12-01T11:40:00Z")
    entry = commute_entry()
    await setup_entry(hass, entry)
    coord = entry.runtime_data.coordinator
    efa.fail = VrrApiError("down")
    freezer.move_to("2026-12-01T11:47:00Z")  # 7 min after the last success
    await coord.async_refresh()
    await hass.async_block_till_done()
    assert not coord.last_update_success
    leave = hass.states.get(ids(hass, entry)["leave_at"])
    assert leave.state == "2026-12-01T11:50:00+00:00"

    freezer.move_to("2026-12-01T12:21:00Z")  # every fetched trip is gone now
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(ids(hass, entry)["leave_at"]).state == "unavailable"


async def test_options_reject_empty_window(hass, efa, freezer):
    freezer.move_to("2026-12-01T11:40:00Z")
    entry = commute_entry(access_time=3)
    await setup_entry(hass, entry)
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(
        r["flow_id"],
        {"access_time": 3, "connections": 3, "lead_time": 2, "delay_threshold": 5,
         "scan_interval": 120, "idle_interval": 0, "window_days": ["0"],
         "window_start": "07:00:00", "window_end": "07:00:00"},
    )
    assert r["errors"] == {"base": "empty_window"}
