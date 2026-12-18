"""Actions: search_location and plan_trip (both return data, used by the trip card)."""

from __future__ import annotations

from datetime import datetime, tzinfo
from typing import Any

import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

from .api import ATTRIBUTION, LOCAL_TZ, Location, TripError, VrrApiError, VrrClient, is_location_id
from .const import DOMAIN

SERVICE_SEARCH_LOCATION = "search_location"
SERVICE_PLAN_TRIP = "plan_trip"

SEARCH_SCHEMA = vol.Schema(
    {
        vol.Required("query"): vol.All(cv.string, vol.Length(min=2)),
        vol.Optional("limit", default=8): vol.All(vol.Coerce(int), vol.Range(min=1, max=20)),
    }
)

PLAN_SCHEMA = vol.Schema(
    {
        vol.Required("origin"): cv.string,
        vol.Required("destination"): cv.string,
        vol.Optional("time"): cv.datetime,
        vol.Optional("arrive_by", default=False): cv.boolean,
        vol.Optional("results", default=4): vol.All(vol.Coerce(int), vol.Range(min=1, max=8)),
    }
)


def _client(hass: HomeAssistant, tz: tzinfo | None = None) -> VrrClient:
    return VrrClient(async_get_clientsession(hass), tz=tz)


async def _resolve(
    hass: HomeAssistant, client: VrrClient, value: str, *, field: str, stops_only: bool = False
) -> Location:
    """Entity id of a VRR Live sensor, an EFA location id, or free text."""
    state = hass.states.get(value) if "." in value and " " not in value else None
    if state is not None:
        stop_id = state.attributes.get("stop_id")
        if not stop_id:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="not_a_vrr_entity",
                translation_placeholders={"entity": value},
            )
        return Location(stop_id, state.attributes.get("stop_name") or stop_id, "stop")
    if is_location_id(value):
        return Location(value, value, "stop" if value.startswith("de:") else "address")

    found = await client.search_locations(value, limit=5)
    if stops_only:
        found = [l for l in found if l.type == "stop"]
    if not found:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="location_not_found",
            translation_placeholders={"field": field, "query": value},
        )
    return found[0]


async def _search_location(call: ServiceCall) -> ServiceResponse:
    try:
        found = await _client(call.hass).search_locations(call.data["query"], call.data["limit"])
    except VrrApiError as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="api_error", translation_placeholders={"error": str(err)}
        ) from err
    return {"locations": [l.as_dict() for l in found], "attribution": ATTRIBUTION}


async def _plan_trip(call: ServiceCall) -> ServiceResponse:
    hass = call.hass
    # Resolve the zone without blocking the event loop (ZoneInfo reads from disk).
    client = _client(hass, await dt_util.async_get_time_zone(LOCAL_TZ))
    when: datetime | None = call.data.get("time")
    if when is not None and when.tzinfo is None:
        when = when.replace(tzinfo=dt_util.get_default_time_zone())
    try:
        origin = await _resolve(hass, client, call.data["origin"], field="origin", stops_only=True)
        destination = await _resolve(hass, client, call.data["destination"], field="destination")
        journeys = await client.plan_trip(
            origin.id, destination.id, when, call.data["arrive_by"], call.data["results"]
        )
    except TripError as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="no_trip", translation_placeholders={"error": str(err)}
        ) from err
    except VrrApiError as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="api_error", translation_placeholders={"error": str(err)}
        ) from err

    result: dict[str, Any] = {
        "origin": origin.as_dict(),
        "destination": destination.as_dict(),
        "journeys": [j.as_dict() for j in journeys],
        "attribution": ATTRIBUTION,
    }
    # Ids given directly have no display name; take it from the trip itself.
    if journeys and destination.name == destination.id:
        result["destination"]["name"] = journeys[0].legs[-1].destination
    if journeys and origin.name == origin.id:
        result["origin"]["name"] = journeys[0].legs[0].origin
    return result


def async_register_services(hass: HomeAssistant) -> None:
    hass.services.async_register(
        DOMAIN,
        SERVICE_SEARCH_LOCATION,
        _search_location,
        schema=SEARCH_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_PLAN_TRIP,
        _plan_trip,
        schema=PLAN_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
