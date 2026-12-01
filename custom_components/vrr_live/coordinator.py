"""Polling coordinator for VRR Live."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import Departure, VrrApiError, VrrClient
from .const import (
    CONF_DESTINATIONS,
    CONF_HIDE_CANCELLED,
    CONF_LINES,
    CONF_NUMBER,
    CONF_OFFSET,
    CONF_PLATFORMS,
    CONF_PRODUCTS,
    CONF_SCAN_INTERVAL,
    CONF_STOP_ID,
    DEFAULT_NUMBER,
    DEFAULT_OFFSET,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)


def split_list(value: str | list[str] | None) -> list[str]:
    """'U11, 107 ;SB16' -> ['u11', '107', 'sb16']"""
    if not value:
        return []
    if isinstance(value, str):
        value = value.replace(";", ",").split(",")
    return [v.strip().casefold() for v in value if v and v.strip()]


_PLATFORM_PREFIXES = ("gleis", "bussteig", "bstg.", "bstg", "steig", "bahnsteig")


def norm_platform(value: str | None) -> str:
    """'Gleis 04' / 'Bstg. 4' / '4' -> '4'"""
    p = (value or "").casefold().strip()
    for prefix in _PLATFORM_PREFIXES:
        if p.startswith(prefix):
            p = p[len(prefix):].strip()
            break
    return p.lstrip("0") or p


@dataclass
class VrrData:
    stop_name: str
    departures: list[Departure]


class VrrCoordinator(DataUpdateCoordinator[VrrData]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        opts = entry.options
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.data[CONF_STOP_ID]}",
            update_interval=timedelta(
                seconds=opts.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
            ),
        )
        self.client = VrrClient(async_get_clientsession(hass))
        self.stop_id: str = entry.data[CONF_STOP_ID]
        self.number: int = int(opts.get(CONF_NUMBER, DEFAULT_NUMBER))
        self.offset: int = int(opts.get(CONF_OFFSET, DEFAULT_OFFSET))
        self.lines = split_list(opts.get(CONF_LINES))
        self.destinations = split_list(opts.get(CONF_DESTINATIONS))
        self.platforms = {norm_platform(p) for p in split_list(opts.get(CONF_PLATFORMS))}
        self.products = set(opts.get(CONF_PRODUCTS) or [])
        self.hide_cancelled: bool = opts.get(CONF_HIDE_CANCELLED, False)

    async def _async_update_data(self) -> VrrData:
        # Ask for more than we show, filters may drop most of them.
        limit = max(40, self.number * 6)
        try:
            stop_name, departures = await self.client.get_departures(self.stop_id, limit)
        except VrrApiError as err:
            raise UpdateFailed(str(err)) from err
        return VrrData(stop_name, departures)

    def filtered(self, now: datetime | None = None) -> list[Departure]:
        """Departures after applying the user's filters, soonest first."""
        if self.data is None:
            return []
        now = now or datetime.now(timezone.utc)
        result = []
        for dep in sorted(self.data.departures, key=lambda d: d.time):
            if dep.minutes(now) < self.offset:
                continue
            if self.hide_cancelled and dep.cancelled:
                continue
            if self.lines and dep.line.casefold().replace(" ", "") not in {
                l.replace(" ", "") for l in self.lines
            }:
                continue
            if self.products and dep.product not in self.products:
                continue
            if self.destinations and not any(
                d in dep.destination.casefold() for d in self.destinations
            ):
                continue
            if self.platforms and norm_platform(dep.platform) not in self.platforms:
                continue
            result.append(dep)
            if len(result) >= self.number:
                break
        return result
