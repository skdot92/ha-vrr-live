"""Minimal async client for the VRR EFA (rapidJSON) API.

Has no Home Assistant imports so it can be tested and reused on its own.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
import html
import logging
import re
import time
from typing import Any
from zoneinfo import ZoneInfo

import aiohttp

_LOGGER = logging.getLogger(__name__)

VERSION = "0.4.0"
# Endpoint the VRR set up for this project. Until it is switched on it answers
# 400, and we fall back to the public one behind the VRR departure monitor.
BASE_URL = "https://efa.vrr.de/ha-vrr-live"
FALLBACK_URL = "https://efa.vrr.de/standard"
PRIMARY_RETRY_SECONDS = 3600
ATTRIBUTION = "Data: Verkehrsverbund Rhein-Ruhr (VRR), https://www.vrr.de/"
TIMEOUT = aiohttp.ClientTimeout(total=15)
HEADERS = {
    "User-Agent": f"ha-vrr-live/{VERSION} (+https://github.com/skdot92/ha-vrr-live)"
}

# EFA product classes as used by VRR, mapped to a stable product key.
# Class 11 ("Sonstige") is resolved by product name, see _product_key().
PRODUCT_CLASSES: dict[int, str] = {
    0: "train",
    1: "sbahn",
    2: "ubahn",
    3: "ubahn",
    4: "tram",
    5: "bus",
    6: "bus",
    7: "bus",
    8: "other",
    9: "ferry",
    10: "ondemand",
    11: "schwebebahn",
    13: "regional",
    14: "longdistance",
    15: "longdistance",
    16: "longdistance",
    17: "sev",
    19: "bus",
}

PRODUCTS = [
    "longdistance",
    "regional",
    "train",
    "sbahn",
    "ubahn",
    "tram",
    "schwebebahn",
    "bus",
    "ondemand",
    "sev",
    "ferry",
    "other",
]

# Which EFA classes to request for a product filter (server-side "inclMOT_x").
# SEV is also published with class 1 (S-Bahn) and 13, so those are included.
PRODUCT_MOTS: dict[str, set[int]] = {
    "longdistance": {14, 15, 16},
    "regional": {13},
    "train": {0},
    "sbahn": {1},
    "ubahn": {2, 3},
    "tram": {4},
    "schwebebahn": {11},
    "bus": {5, 6, 7, 19},
    "ondemand": {10, 11},
    "sev": {1, 13, 17},
    "ferry": {9},
    "other": {8, 11, 12, 18},
}

GENERIC_INFO = re.compile(r"^\W*\w+\W*$")  # "Störung.", "Information."
TAG = re.compile(r"<[^>]+>")


class VrrApiError(Exception):
    """The EFA API could not be reached or answered garbage."""


class StopNotFound(VrrApiError):
    """The stop id is unknown to the EFA (removed or renamed)."""


@dataclass
class Stop:
    id: str
    name: str
    locality: str | None = None
    products: list[str] = field(default_factory=list)


@dataclass
class Departure:
    line: str
    destination: str
    product: str
    product_name: str
    platform: str | None
    platform_id: str | None  # stable id of the stop side, e.g. de:05914:2040:0:2
    planned: datetime
    estimated: datetime | None
    delay: int | None  # minutes; None without realtime
    cancelled: bool
    realtime: bool
    planned_platform: str | None = None
    platform_changed: bool = False
    delay_reason: str | None = None
    infos: list[str] = field(default_factory=list)
    route: str | None = None

    @property
    def time(self) -> datetime:
        return self.estimated or self.planned

    def minutes(self, now: datetime | None = None) -> int:
        now = now or datetime.now(timezone.utc)
        return int((self.time - now).total_seconds() // 60)

    def as_dict(self, now: datetime | None = None) -> dict[str, Any]:
        return {
            "line": self.line,
            "destination": self.destination,
            "direction": self.destination,
            "product": self.product,
            "product_name": self.product_name,
            "platform": self.platform,
            "platform_id": self.platform_id,
            "planned_platform": self.planned_platform,
            "platform_changed": self.platform_changed,
            "planned": self.planned.isoformat(),
            "estimated": self.estimated.isoformat() if self.estimated else None,
            "time": self.time.isoformat(),
            "minutes": self.minutes(now),
            "delay": self.delay,
            "cancelled": self.cancelled,
            "realtime": self.realtime,
            "delay_reason": self.delay_reason,
            "infos": self.infos,
        }


@dataclass
class Direction:
    """One side / platform of a stop and where departures from it go."""

    id: str
    platform: str | None
    destinations: list[str]
    lines: list[str]
    products: list[str]

    @property
    def label(self) -> str:
        dest = ", ".join(self.destinations[:3]) + (" …" if len(self.destinations) > 3 else "")
        lines = ", ".join(self.lines[:6]) + (" …" if len(self.lines) > 6 else "")
        prefix = f"{self.platform} · " if self.platform else ""
        return f"{prefix}→ {dest} ({lines})"


def _parse(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _d(value: Any) -> dict[str, Any]:
    """The API sometimes sends explicit nulls – treat them as empty dicts."""
    return value if isinstance(value, dict) else {}


def _l(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _clean(text: str | None) -> str:
    return " ".join(html.unescape(TAG.sub(" ", text or "")).split())


class _NotProvisioned(VrrApiError):
    """The project endpoint is not set up (yet)."""


# Shared by all clients: when the project endpoint was last found missing.
_primary_missing_at: float | None = None


class VrrClient:
    """Talks to the VRR EFA interface."""

    def __init__(self, session: aiohttp.ClientSession, base_url: str | None = None) -> None:
        self._session = session
        self._base = base_url.rstrip("/") if base_url else None

    async def _get(self, endpoint: str, params: dict[str, Any]) -> dict[str, Any]:
        global _primary_missing_at
        if self._base:
            return await self._fetch(self._base, endpoint, params)
        if _primary_missing_at is not None and (
            time.monotonic() - _primary_missing_at < PRIMARY_RETRY_SECONDS
        ):
            return await self._fetch(FALLBACK_URL, endpoint, params)
        try:
            data = await self._fetch(BASE_URL, endpoint, params)
        except _NotProvisioned:
            if _primary_missing_at is None:
                _LOGGER.info("%s is not available yet, using %s", BASE_URL, FALLBACK_URL)
            _primary_missing_at = time.monotonic()
            return await self._fetch(FALLBACK_URL, endpoint, params)
        if _primary_missing_at is not None:
            _LOGGER.info("Now using %s", BASE_URL)
            _primary_missing_at = None
        return data

    async def _fetch(self, base: str, endpoint: str, params: dict[str, Any]) -> dict[str, Any]:
        params = {"outputFormat": "rapidJSON", **params}
        try:
            async with self._session.get(
                f"{base}/{endpoint}", params=params, headers=HEADERS, timeout=TIMEOUT
            ) as resp:
                if (
                    base == BASE_URL
                    and resp.status in (400, 403, 404)
                    and "json" not in (resp.content_type or "")
                ):
                    raise _NotProvisioned(f"{base}: HTTP {resp.status}")
                resp.raise_for_status()
                data = await resp.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as err:
            raise VrrApiError(f"{endpoint} failed: {err}") from err
        if not isinstance(data, dict):
            raise VrrApiError(f"{endpoint}: unexpected response")
        return data

    async def search_stops(self, query: str) -> list[Stop]:
        data = await self._get(
            "XML_STOPFINDER_REQUEST",
            {"type_sf": "any", "name_sf": query, "locationServerActive": 1},
        )
        locations = [l for l in _l(data.get("locations")) if isinstance(l, dict)]
        stops: list[Stop] = []
        for loc in sorted(locations, key=lambda l: -(l.get("matchQuality") or 0)):
            if loc.get("type") != "stop" or not loc.get("id"):
                continue
            products = sorted(
                {PRODUCT_CLASSES.get(c, "other") for c in _l(loc.get("productClasses"))},
                key=PRODUCTS.index,
            )
            stops.append(
                Stop(
                    id=loc["id"],
                    name=loc.get("name") or loc["id"],
                    locality=_d(loc.get("parent")).get("name"),
                    products=products,
                )
            )
        return stops

    async def get_departures(
        self, stop_id: str, limit: int = 40, mots: set[int] | None = None
    ) -> tuple[str, list[Departure]]:
        """Return (stop name, departures) for a stop id like ``de:05113:9289``.

        ``mots`` restricts the request to EFA product classes server-side.
        """
        params: dict[str, Any] = {
            "mode": "direct",
            "type_dm": "any",
            "name_dm": stop_id,
            "useRealtime": 1,
            "useAllStops": 1,
            "limit": limit,
        }
        if mots:
            params["includedMeans"] = "checkbox"
            params.update({f"inclMOT_{m}": "on" for m in sorted(mots)})
        data = await self._get("XML_DM_REQUEST", params)

        locations = [l for l in _l(data.get("locations")) if isinstance(l, dict)]
        if not locations:
            raise StopNotFound(f"stop {stop_id} not found")
        stop_name = locations[0].get("name") or stop_id

        departures: list[Departure] = []
        seen: set[tuple] = set()
        for event in _l(data.get("stopEvents")):
            try:
                dep = parse_stop_event(event)
            except (KeyError, TypeError, AttributeError, ValueError) as err:
                _LOGGER.debug("Skipping unparsable stop event: %s", err)
                continue
            if dep is None:
                continue
            # The same train is sometimes delivered by two feeds.
            if dep.product in ("longdistance", "regional"):
                key = (dep.line, dep.planned)
                if key in seen:
                    continue
                seen.add(key)
            departures.append(dep)
        return stop_name, departures

    async def search_locations(self, query: str, limit: int = 10) -> list[Location]:
        data = await self._get(
            "XML_STOPFINDER_REQUEST",
            {"type_sf": "any", "name_sf": query, "locationServerActive": 1},
        )
        locations = [l for l in _l(data.get("locations")) if isinstance(l, dict) and l.get("id")]
        result = []
        for loc in sorted(locations, key=lambda l: -(l.get("matchQuality") or 0)):
            kind = LOCATION_TYPES.get(loc.get("type", ""))
            if kind is None:
                continue
            result.append(
                Location(
                    id=loc["id"],
                    name=loc.get("name") or loc["id"],
                    type=kind,
                    locality=_d(loc.get("parent")).get("name"),
                )
            )
            if len(result) >= limit:
                break
        return result


    async def plan_trip(
        self,
        origin: str,
        destination: str,
        when: datetime | None = None,
        arrive_by: bool = False,
        count: int = 4,
    ) -> list[Journey]:
        """Journeys from ``origin`` to ``destination`` (both EFA location ids)."""
        params: dict[str, Any] = {
            "type_origin": "any",
            "name_origin": origin,
            "type_destination": "any",
            "name_destination": destination,
            "locationServerActive": 1,
            "useRealtime": 1,
            "calcNumberOfTrips": max(1, min(count, 8)),
            "genC": 0,
        }
        if when is not None:
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            local = when.astimezone(ZoneInfo(LOCAL_TZ))
            params["itdDate"] = local.strftime("%Y%m%d")
            params["itdTime"] = local.strftime("%H%M")
            params["itdTripDateTimeDepArr"] = "arr" if arrive_by else "dep"
        data = await self._get("XML_TRIP_REQUEST2", params)

        journeys = [j for j in map(parse_journey, _l(data.get("journeys"))) if j]
        if not journeys:
            errors = [
                m.get("text") or str(m.get("code"))
                for m in _l(data.get("systemMessages"))
                if isinstance(m, dict) and m.get("type") == "error"
            ]
            if errors:
                raise TripError("; ".join(errors))
        return journeys


def directions_from(departures: list[Departure]) -> list[Direction]:
    """Group departures by stop side so users can pick a direction."""
    groups: dict[str, list[Departure]] = {}
    for dep in departures:
        key = dep.platform_id or f"platform:{dep.platform or '?'}"
        groups.setdefault(key, []).append(dep)
    result = []
    for key, deps in groups.items():
        dests = [d for d, _ in Counter(d.destination for d in deps).most_common()]
        lines = sorted({d.line for d in deps}, key=_line_sort)
        products = sorted({d.product for d in deps}, key=PRODUCTS.index)
        result.append(Direction(key, deps[0].platform, dests, lines, products))
    return sorted(result, key=lambda d: _line_sort(d.platform or "zzz"))


def _line_sort(value: str) -> tuple:
    m = re.match(r"(\D*)(\d*)(.*)", value)
    prefix, num, rest = m.groups() if m else (value, "", "")
    return (prefix, int(num) if num else 0, rest)


def _product_key(product: dict[str, Any], trans: dict[str, Any]) -> str:
    cls = product.get("class", -1)
    name = (product.get("name") or "").casefold()
    if name == "sev" or str(trans.get("number", "")).startswith("SEV"):
        return "sev"
    if cls == 11:
        # VRR uses class 11 for the Wuppertal Schwebebahn *and* TaxiBus lines.
        return "schwebebahn" if "schwebe" in name else "ondemand"
    return PRODUCT_CLASSES.get(cls, "other")


def _info_text(link: dict[str, Any]) -> str | None:
    title = _clean(link.get("title"))
    subtitle = _clean(link.get("subtitle"))
    content = _clean(link.get("content"))
    for candidate in (title, subtitle):
        if candidate and not GENERIC_INFO.match(candidate):
            return candidate
    if content:
        return content if len(content) <= 160 else content[:157].rsplit(" ", 1)[0] + " …"
    return title or subtitle or None


def parse_stop_event(event: Any) -> Departure | None:
    """Turn one EFA stop event into a Departure; None if it has no usable time."""
    if not isinstance(event, dict):
        return None
    trans = _d(event.get("transportation"))
    product = _d(trans.get("product"))
    trans_props = _d(trans.get("properties"))
    location = _d(event.get("location"))
    loc_props = _d(location.get("properties"))
    event_props = _d(event.get("properties"))

    planned = _parse(event.get("departureTimePlanned")) or _parse(
        event.get("departureTimeBaseTimetable")
    )
    estimated = _parse(event.get("departureTimeEstimated"))
    if planned is None:
        if estimated is None:
            return None
        planned = estimated
    delay = round((estimated - planned).total_seconds() / 60) if estimated else None

    line = trans.get("disassembledName")
    if not line:
        # Long-distance trains: "ICE 547" from trainType + trainNumber.
        train_type = trans_props.get("trainType")
        number = trans_props.get("trainNumber") or trans.get("number")
        if train_type and number:
            line = f"{train_type} {number}"
        else:
            line = trans.get("number") or trans.get("name") or "?"
    line = str(line)

    infos: list[str] = []
    for info in _l(event.get("infos")):
        for link in _l(_d(info).get("infoLinks")):
            text = _info_text(_d(link))
            if text and text not in infos:
                infos.append(text)

    delay_reason = None
    for hint in _l(event.get("hints")):
        hint = _d(hint)
        if hint.get("type") == "RTIncidentCall" and hint.get("content"):
            delay_reason = _clean(hint["content"])
            break

    platform = loc_props.get("platformName") or loc_props.get("platform") or None
    planned_platform = loc_props.get("plannedPlatformName") or None
    platform_changed = event_props.get("platformChange") == "changed" or bool(
        planned_platform and platform and planned_platform != platform
    )

    status = set(_l(event.get("realtimeStatus"))) | set(_l(loc_props.get("realtimeStatus")))
    cancelled = bool(event.get("isCancelled")) or "DEPARTURE_CANCELLED" in status

    platform_id = location.get("id") if location.get("type") == "platform" else None

    return Departure(
        line=line,
        destination=_d(trans.get("destination")).get("name") or "",
        product=_product_key(product, trans),
        product_name=product.get("name") or "",
        platform=str(platform) if platform else None,
        platform_id=platform_id,
        planned=planned,
        estimated=estimated,
        delay=delay,
        cancelled=cancelled,
        realtime=bool(event.get("isRealtimeControlled")) and estimated is not None,
        planned_platform=str(planned_platform) if planned_platform else None,
        platform_changed=platform_changed,
        delay_reason=delay_reason,
        infos=infos,
        route=trans.get("description"),
    )


# --- trip planning -------------------------------------------------------------

LOCAL_TZ = "Europe/Berlin"
FOOTPATH_CLASSES = {97, 98, 99, 100}
LOCATION_TYPES = {
    "stop": "stop",
    "platform": "stop",
    "singlehouse": "address",
    "street": "street",
    "poi": "poi",
    "locality": "locality",
    "suburb": "locality",
    "address": "address",
}
_ID_PREFIXES = ("de:", "streetID:", "poiID:", "placeID:", "coord:", "suburbID:")


def is_location_id(value: str) -> bool:
    return value.startswith(_ID_PREFIXES)


class TripError(VrrApiError):
    """The trip request could not be answered (e.g. ambiguous destination)."""


@dataclass
class Location:
    id: str
    name: str
    type: str  # stop | address | street | poi | locality
    locality: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "type": self.type, "locality": self.locality}


@dataclass
class Leg:
    mode: str  # product key, or "walk"
    line: str | None
    direction: str | None
    origin: str
    origin_platform: str | None
    departure_planned: datetime | None
    departure_estimated: datetime | None
    destination: str
    destination_platform: str | None
    arrival_planned: datetime | None
    arrival_estimated: datetime | None
    duration: int  # minutes
    cancelled: bool = False
    realtime: bool = False
    infos: list[str] = field(default_factory=list)

    @property
    def departure(self) -> datetime | None:
        return self.departure_estimated or self.departure_planned

    @property
    def arrival(self) -> datetime | None:
        return self.arrival_estimated or self.arrival_planned

    @staticmethod
    def _delay(planned: datetime | None, estimated: datetime | None) -> int | None:
        if planned and estimated:
            return round((estimated - planned).total_seconds() / 60)
        return None

    def as_dict(self) -> dict[str, Any]:
        iso = lambda dt: dt.isoformat() if dt else None  # noqa: E731
        return {
            "mode": self.mode,
            "line": self.line,
            "direction": self.direction,
            "origin": self.origin,
            "origin_platform": self.origin_platform,
            "departure": iso(self.departure),
            "departure_planned": iso(self.departure_planned),
            "departure_delay": self._delay(self.departure_planned, self.departure_estimated),
            "destination": self.destination,
            "destination_platform": self.destination_platform,
            "arrival": iso(self.arrival),
            "arrival_planned": iso(self.arrival_planned),
            "arrival_delay": self._delay(self.arrival_planned, self.arrival_estimated),
            "duration": self.duration,
            "cancelled": self.cancelled,
            "realtime": self.realtime,
            "infos": self.infos,
        }


@dataclass
class Journey:
    legs: list[Leg]
    interchanges: int

    @property
    def departure(self) -> datetime | None:
        return self.legs[0].departure if self.legs else None

    @property
    def arrival(self) -> datetime | None:
        return self.legs[-1].arrival if self.legs else None

    def as_dict(self) -> dict[str, Any]:
        dep, arr = self.departure, self.arrival
        rides = [l for l in self.legs if l.mode != "walk"]
        # A transfer is tight if the next ride leaves less than 2 min after we arrive.
        tight = []
        for prev, nxt in zip(self.legs, self.legs[1:]):
            if prev.arrival and nxt.departure and nxt.mode != "walk":
                gap = (nxt.departure - prev.arrival).total_seconds() / 60
                if gap < 2:
                    tight.append(nxt.origin)
        return {
            "departure": dep.isoformat() if dep else None,
            "arrival": arr.isoformat() if arr else None,
            "duration": round((arr - dep).total_seconds() / 60) if dep and arr else None,
            "interchanges": self.interchanges,
            "cancelled": any(l.cancelled for l in rides),
            "max_delay": max((l._delay(l.arrival_planned, l.arrival_estimated) or 0 for l in rides), default=0),
            "tight_transfers": tight,
            "legs": [l.as_dict() for l in self.legs],
        }


def _platform(point: dict[str, Any]) -> str | None:
    props = _d(point.get("properties"))
    value = props.get("platformName") or props.get("platform")
    if not value and point.get("type") == "platform":
        value = point.get("disassembledName")
    return str(value) if value else None


def _point_name(point: dict[str, Any]) -> str:
    parent = _d(point.get("parent"))
    if point.get("type") == "platform" and parent.get("name"):
        return parent["name"]
    return point.get("name") or parent.get("name") or ""


def parse_leg(leg: Any) -> Leg | None:
    if not isinstance(leg, dict):
        return None
    trans = _d(leg.get("transportation"))
    product = _d(trans.get("product"))
    origin = _d(leg.get("origin"))
    dest = _d(leg.get("destination"))
    walk = product.get("class") in FOOTPATH_CLASSES or (
        not trans and (leg.get("footPathInfo") or leg.get("interchange"))
    )
    status = set(_l(leg.get("realtimeStatus")))
    status |= set(_l(_d(origin.get("properties")).get("realtimeStatus")))
    cancelled = bool(leg.get("isCancelled")) or bool(
        status & {"TRIP_CANCELLED", "DEPARTURE_CANCELLED"}
    )

    line = None
    if not walk:
        line = trans.get("disassembledName")
        if not line:
            props = _d(trans.get("properties"))
            if props.get("trainType") and props.get("trainNumber"):
                line = f"{props['trainType']} {props['trainNumber']}"
            else:
                line = trans.get("number") or trans.get("name")

    infos: list[str] = []
    for info in _l(leg.get("infos")):
        for link in _l(_d(info).get("infoLinks")):
            text = _info_text(_d(link))
            if text and text not in infos:
                infos.append(text)

    return Leg(
        mode="walk" if walk else _product_key(product, trans),
        line=str(line) if line else None,
        direction=None if walk else (_d(trans.get("destination")).get("name") or None),
        origin=_point_name(origin),
        origin_platform=None if walk else _platform(origin),
        departure_planned=_parse(origin.get("departureTimePlanned")),
        departure_estimated=_parse(origin.get("departureTimeEstimated")),
        destination=_point_name(dest),
        destination_platform=None if walk else _platform(dest),
        arrival_planned=_parse(dest.get("arrivalTimePlanned")),
        arrival_estimated=_parse(dest.get("arrivalTimeEstimated")),
        duration=round((leg.get("duration") or 0) / 60),
        cancelled=cancelled,
        realtime=bool(leg.get("isRealtimeControlled")),
        infos=infos,
    )


def parse_journey(journey: Any) -> Journey | None:
    if not isinstance(journey, dict):
        return None
    legs = []
    for raw in _l(journey.get("legs")):
        try:
            leg = parse_leg(raw)
        except (KeyError, TypeError, AttributeError, ValueError) as err:
            _LOGGER.debug("Skipping unparsable leg: %s", err)
            return None
        if leg is not None:
            legs.append(leg)
    if not legs:
        return None
    rides = sum(1 for l in legs if l.mode != "walk")
    return Journey(legs, int(journey.get("interchanges") or max(rides - 1, 0)))
