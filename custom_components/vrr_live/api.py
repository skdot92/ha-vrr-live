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
from typing import Any

import aiohttp

_LOGGER = logging.getLogger(__name__)

VERSION = "0.2.0"
BASE_URL = "https://efa.vrr.de/standard"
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


class VrrClient:
    """Talks to efa.vrr.de."""

    def __init__(self, session: aiohttp.ClientSession, base_url: str = BASE_URL) -> None:
        self._session = session
        self._base = base_url.rstrip("/")

    async def _get(self, endpoint: str, params: dict[str, Any]) -> dict[str, Any]:
        params = {"outputFormat": "rapidJSON", **params}
        try:
            async with self._session.get(
                f"{self._base}/{endpoint}", params=params, headers=HEADERS, timeout=TIMEOUT
            ) as resp:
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
