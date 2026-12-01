"""Minimal async client for the VRR EFA (rapidJSON) API.

Has no Home Assistant imports so it can be tested and reused on its own.
"""

from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

import aiohttp

BASE_URL = "https://efa.vrr.de/standard"
TIMEOUT = aiohttp.ClientTimeout(total=20)
HEADERS = {"User-Agent": "ha-vrr-live (Home Assistant integration)"}

# EFA product classes as used by VRR, mapped to a stable product key.
PRODUCT_CLASSES: dict[int, str] = {
    0: "train",  # Zug (generic)
    1: "sbahn",
    2: "ubahn",  # U-Bahn / Stadtbahn
    3: "ubahn",  # Stadtbahn
    4: "tram",
    5: "bus",
    6: "bus",  # Regionalbus
    7: "bus",  # Schnellbus
    8: "other",  # Seil-/Zahnradbahn
    9: "ferry",
    10: "ondemand",  # AST / Rufbus
    11: "schwebebahn",
    13: "regional",
    14: "longdistance",
    15: "longdistance",  # IC/EC
    16: "longdistance",  # ICE
    17: "sev",  # Schienenersatzverkehr
    19: "bus",  # Bürgerbus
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


class VrrApiError(Exception):
    """Raised when the EFA API cannot be reached or answers garbage."""


@dataclass
class Stop:
    id: str
    name: str
    locality: str | None = None


@dataclass
class Departure:
    line: str
    destination: str
    product: str
    product_name: str
    platform: str | None
    planned: str  # ISO 8601, UTC
    estimated: str | None  # ISO 8601, UTC
    delay: int | None  # minutes, None if no realtime
    cancelled: bool
    realtime: bool
    infos: list[str] = field(default_factory=list)

    @property
    def time(self) -> datetime:
        return _parse(self.estimated or self.planned)

    def minutes(self, now: datetime | None = None) -> int:
        now = now or datetime.now(timezone.utc)
        return int((self.time - now).total_seconds() // 60)

    def as_dict(self, now: datetime | None = None) -> dict[str, Any]:
        data = asdict(self)
        data["minutes"] = self.minutes(now)
        data["time"] = self.time.isoformat()
        return data


def _parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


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
                return await resp.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as err:
            raise VrrApiError(f"{endpoint} failed: {err}") from err

    async def search_stops(self, query: str) -> list[Stop]:
        data = await self._get(
            "XML_STOPFINDER_REQUEST",
            {"type_sf": "any", "name_sf": query, "locationServerActive": 1},
        )
        stops: list[Stop] = []
        for loc in sorted(
            data.get("locations", []), key=lambda l: -l.get("matchQuality", 0)
        ):
            if loc.get("type") != "stop":
                continue
            stops.append(
                Stop(
                    id=loc["id"],
                    name=loc.get("name", loc["id"]),
                    locality=(loc.get("parent") or {}).get("name"),
                )
            )
        return stops

    async def get_departures(self, stop_id: str, limit: int = 40) -> tuple[str, list[Departure]]:
        """Return (stop name, departures) for a stop id like ``de:05113:9289``."""
        data = await self._get(
            "XML_DM_REQUEST",
            {
                "mode": "direct",
                "type_dm": "any",
                "name_dm": stop_id,
                "useRealtime": 1,
                "useAllStops": 1,
                "limit": limit,
            },
        )
        locations = data.get("locations") or []
        stop_name = locations[0].get("name", stop_id) if locations else stop_id
        return stop_name, [parse_stop_event(e) for e in data.get("stopEvents", [])]


def parse_stop_event(event: dict[str, Any]) -> Departure:
    trans = event.get("transportation", {})
    product = trans.get("product", {})
    loc_props = (event.get("location") or {}).get("properties", {})

    planned = event.get("departureTimePlanned") or event.get("departureTimeBaseTimetable")
    estimated = event.get("departureTimeEstimated")
    delay = None
    if estimated and planned:
        delay = round((_parse(estimated) - _parse(planned)).total_seconds() / 60)

    line = trans.get("disassembledName") or trans.get("number") or trans.get("name") or "?"
    # Long-distance trains have no disassembledName, only a number ("644").
    if not trans.get("disassembledName") and product.get("name") in ("ICE", "IC", "EC", "IC/EC"):
        line = f"{product['name']} {trans.get('number', '')}".strip()

    infos = []
    for info in event.get("infos", []) or []:
        for link in info.get("infoLinks", []) or []:
            title = link.get("title") or link.get("subtitle")
            if title and title not in infos:
                infos.append(title)

    product_class = product.get("class", -1)
    product_key = PRODUCT_CLASSES.get(product_class, "other")
    if product.get("name") == "SEV" or str(trans.get("number", "")).startswith("SEV"):
        product_key = "sev"

    return Departure(
        line=line,
        destination=(trans.get("destination") or {}).get("name", ""),
        product=product_key,
        product_name=product.get("name", ""),
        platform=loc_props.get("platformName") or loc_props.get("platform"),
        planned=planned,
        estimated=estimated,
        delay=delay,
        cancelled=bool(event.get("isCancelled")),
        realtime=bool(event.get("isRealtimeControlled")) and estimated is not None,
        infos=infos,
    )
