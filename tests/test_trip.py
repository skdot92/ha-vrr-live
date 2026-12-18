"""Trip planning: parser and the plan_trip / search_location actions (offline)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import threading
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.setup import async_setup_component

from custom_components.vrr_live.api import ATTRIBUTION, TripError, VrrApiError, VrrClient, parse_journey, parse_leg
from custom_components.vrr_live.const import DOMAIN

from .conftest import load

GRUND = "de:05914:2040"
DEST_TEXT = "Essen Rüttenscheider Straße 1"
DEST_ID = load("sf_ruettenscheider")["response"]["locations"][0]["id"]


def test_parse_journeys() -> None:
    raw = load("trip_grund_ruettenscheider")["response"]["journeys"]
    journeys = [parse_journey(j) for j in raw]
    assert journeys and all(journeys)
    for j in journeys:
        d = j.as_dict()
        assert d["departure"] < d["arrival"] and d["duration"] > 0
        rides = [l for l in d["legs"] if l["mode"] != "walk"]
        assert rides and all(l["line"] and l["direction"] for l in rides)
        assert d["interchanges"] == max(len(rides) - 1, 0)
        # Walking legs have no line but a duration.
        assert all(l["line"] is None and l["duration"] >= 0 for l in d["legs"] if l["mode"] == "walk")
    first = journeys[0].as_dict()["legs"][0]
    assert first["origin"] == "Hagen Grundschötteler Str." and first["origin_platform"]


@pytest.mark.parametrize("leg", [None, {}, {"transportation": None, "origin": None, "destination": None}])
def test_parse_bad_legs(leg) -> None:
    parse_leg(leg)  # must not raise


async def test_plan_trip_client(efa) -> None:
    client = VrrClient(None)
    dest = (await client.search_locations(DEST_TEXT))[0]
    assert dest.type == "address" and dest.name == "Essen, Rüttenscheider Str. 1"
    when = datetime(2026, 12, 1, 7, 30, tzinfo=timezone.utc)
    journeys = await client.plan_trip(GRUND, dest.id, when, arrive_by=True, count=3)
    assert journeys
    params = [p for e, p in efa.calls if e == "XML_TRIP_REQUEST2"][-1]
    # 07:30 UTC is 08:30 in Germany in December.
    assert (params["itdDate"], params["itdTime"], params["itdTripDateTimeDepArr"]) == ("20261201", "0830", "arr")
    assert params["genC"] == 0


def _dest_id() -> str:
    return load("sf_ruettenscheider")["response"]["locations"][0]["id"]


async def test_plan_trip_uses_given_zone(efa) -> None:
    """A zone passed in is used as is; nothing is loaded from disk on the loop."""
    with patch("custom_components.vrr_live.api.ZoneInfo", side_effect=AssertionError):
        client = VrrClient(None, tz=timezone(timedelta(hours=1)))
        when = datetime(2026, 12, 1, 7, 30, tzinfo=timezone.utc)
        await client.plan_trip(GRUND, _dest_id(), when)
    params = [p for e, p in efa.calls if e == "XML_TRIP_REQUEST2"][-1]
    assert params["itdTime"] == "0830"


async def test_plan_trip_loads_zone_off_loop(efa) -> None:
    """Without a zone, ZoneInfo is built in an executor thread, once."""
    loop_thread = threading.get_ident()
    threads: list[int] = []

    def fake_zone(key: str) -> ZoneInfo:
        threads.append(threading.get_ident())
        return ZoneInfo(key)

    when = datetime(2026, 12, 1, 7, 30, tzinfo=timezone.utc)
    with (
        patch("custom_components.vrr_live.api._local_tz", None),
        patch("custom_components.vrr_live.api.ZoneInfo", side_effect=fake_zone),
    ):
        client = VrrClient(None)
        await client.plan_trip(GRUND, _dest_id(), when)
        await client.plan_trip(GRUND, _dest_id(), when)
    assert threads and loop_thread not in threads
    assert len(threads) == 1


async def test_ambiguous_destination_raises(efa) -> None:
    with pytest.raises(TripError, match="multiple matches"):
        await VrrClient(None).plan_trip(GRUND, "Hagen Volme Galerie")


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    assert await async_setup_component(hass, DOMAIN, {})
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Grund",
        version=1,
        minor_version=2,
        data={"stop_id": GRUND, "stop_name": "Hagen, Grundschötteler Str."},
        options={"number": 6},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_actions(hass: HomeAssistant, efa, at_fixture_time) -> None:
    await _setup(hass)

    found = await hass.services.async_call(
        DOMAIN, "search_location", {"query": DEST_TEXT}, blocking=True, return_response=True
    )
    assert found["locations"][0]["type"] == "address"
    assert "vrr.de" in found["attribution"]

    # Origin given as the departures sensor, destination as free text.
    res = await hass.services.async_call(
        DOMAIN,
        "plan_trip",
        {"origin": "sensor.grund_departures", "destination": DEST_TEXT, "results": 3},
        blocking=True,
        return_response=True,
    )
    assert res["origin"] == {"id": GRUND, "name": "Hagen, Grundschötteler Str.", "type": "stop", "locality": None}
    assert res["destination"]["name"] == "Essen, Rüttenscheider Str. 1"
    assert res["attribution"] == ATTRIBUTION
    assert res["journeys"] and res["journeys"][0]["legs"][-1]["destination"] == "Essen, Rüttenscheider Str. 1"
    trip = [p for e, p in efa.calls if e == "XML_TRIP_REQUEST2"][-1]
    assert trip["name_origin"] == GRUND and trip["calcNumberOfTrips"] == 3


async def test_action_errors(hass: HomeAssistant, efa, at_fixture_time) -> None:
    await _setup(hass)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "plan_trip", {"origin": "sun.sun", "destination": DEST_TEXT},
            blocking=True, return_response=True,
        )
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "plan_trip", {"origin": GRUND, "destination": "nirgendwo"},
            blocking=True, return_response=True,
        )
    # A raw (ambiguous) id-less destination that EFA rejects surfaces as an error.
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            DOMAIN, "plan_trip", {"origin": GRUND, "destination": "poiID:1:2:3"},
            blocking=True, return_response=True,
        )


async def test_action_api_errors(hass: HomeAssistant, efa, at_fixture_time) -> None:
    await _setup(hass)
    efa.fail = VrrApiError("down")
    with pytest.raises(HomeAssistantError, match="down"):
        await hass.services.async_call(
            DOMAIN, "search_location", {"query": DEST_TEXT}, blocking=True, return_response=True
        )
    with pytest.raises(HomeAssistantError, match="down"):
        await hass.services.async_call(
            DOMAIN, "plan_trip", {"origin": GRUND, "destination": DEST_ID},
            blocking=True, return_response=True,
        )


async def test_action_origin_entity_without_stop(hass: HomeAssistant, efa, at_fixture_time) -> None:
    await _setup(hass)
    hass.states.async_set("sensor.outside", "3")
    with pytest.raises(ServiceValidationError, match="not a VRR Live sensor"):
        await hass.services.async_call(
            DOMAIN, "plan_trip", {"origin": "sensor.outside", "destination": DEST_TEXT},
            blocking=True, return_response=True,
        )


async def test_action_with_ids_and_local_time(hass: HomeAssistant, efa, at_fixture_time) -> None:
    """Raw ids get their names from the trip; a naive time is HA's local time."""
    await hass.config.async_set_time_zone("Europe/Berlin")
    await _setup(hass)
    res = await hass.services.async_call(
        DOMAIN,
        "plan_trip",
        {"origin": GRUND, "destination": DEST_ID, "time": "2026-12-01 08:30:00"},
        blocking=True,
        return_response=True,
    )
    assert res["origin"]["name"] == res["journeys"][0]["legs"][0]["origin"] != GRUND
    assert res["destination"]["name"] == "Essen, Rüttenscheider Str. 1"
    trip = [p for e, p in efa.calls if e == "XML_TRIP_REQUEST2"][-1]
    assert (trip["itdDate"], trip["itdTime"]) == ("20261201", "0830")


async def test_client_naive_time_is_utc(efa) -> None:
    await VrrClient(None).plan_trip(GRUND, DEST_ID, datetime(2026, 12, 1, 7, 30))
    params = [p for e, p in efa.calls if e == "XML_TRIP_REQUEST2"][-1]
    assert params["itdTime"] == "0830"


@pytest.mark.parametrize("journey", [None, "x", {"legs": []}])
def test_parse_bad_journeys(journey) -> None:
    assert parse_journey(journey) is None
