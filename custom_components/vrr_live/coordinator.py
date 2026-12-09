"""One shared poller per stop; every config entry applies its own filter profile."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import logging
import random
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    PRODUCT_MOTS,
    Departure,
    Direction,
    StopNotFound,
    VrrApiError,
    VrrClient,
    directions_from,
)
from .const import (
    CONF_DELAY_THRESHOLD,
    CONF_DESTINATIONS,
    CONF_DIRECTIONS,
    CONF_EXCLUDE_DESTINATIONS,
    CONF_HIDE_CANCELLED,
    CONF_LINES,
    CONF_NUMBER,
    CONF_OFFSET,
    CONF_PLATFORMS,
    CONF_PRODUCTS,
    CONF_SCAN_INTERVAL,
    CONF_STOP_ID,
    DEFAULT_DELAY_THRESHOLD,
    DEFAULT_NUMBER,
    DEFAULT_OFFSET,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MIN_SCAN_INTERVAL,
    STALE_AFTER_SECONDS,
)

_LOGGER = logging.getLogger(__name__)
MAX_BACKOFF = timedelta(minutes=15)

_PLATFORM_PREFIXES = ("gleis", "bussteig", "bstg.", "bstg", "steig", "bahnsteig")


def split_list(value: str | list[str] | None) -> list[str]:
    """'U11, 107 ;SB16' -> ['u11', '107', 'sb16']"""
    if not value:
        return []
    if isinstance(value, str):
        value = value.replace(";", ",").split(",")
    return [str(v).strip().casefold() for v in value if v and str(v).strip()]


def norm_platform(value: str | None) -> str:
    """'Gleis 04' / 'Bstg. 4' / '4' -> '4'"""
    p = (value or "").casefold().strip()
    for prefix in _PLATFORM_PREFIXES:
        if p.startswith(prefix):
            p = p[len(prefix) :].strip()
            break
    return p.lstrip("0") or p


def norm_line(value: str) -> str:
    return value.casefold().replace(" ", "")


@dataclass
class Profile:
    """The filter settings of one config entry."""

    number: int = DEFAULT_NUMBER
    offset: int = DEFAULT_OFFSET
    lines: set[str] = field(default_factory=set)
    products: set[str] = field(default_factory=set)
    directions: set[str] = field(default_factory=set)
    platforms: set[str] = field(default_factory=set)
    destinations: list[str] = field(default_factory=list)
    exclude_destinations: list[str] = field(default_factory=list)
    hide_cancelled: bool = False
    delay_threshold: int = DEFAULT_DELAY_THRESHOLD
    scan_interval: int = DEFAULT_SCAN_INTERVAL

    @classmethod
    def from_options(cls, opts: dict[str, Any]) -> Profile:
        return cls(
            number=int(opts.get(CONF_NUMBER, DEFAULT_NUMBER)),
            offset=int(opts.get(CONF_OFFSET, DEFAULT_OFFSET)),
            lines={norm_line(l) for l in split_list(opts.get(CONF_LINES))},
            products=set(opts.get(CONF_PRODUCTS) or []),
            directions=set(opts.get(CONF_DIRECTIONS) or []),
            platforms={norm_platform(p) for p in split_list(opts.get(CONF_PLATFORMS))},
            destinations=split_list(opts.get(CONF_DESTINATIONS)),
            exclude_destinations=split_list(opts.get(CONF_EXCLUDE_DESTINATIONS)),
            hide_cancelled=bool(opts.get(CONF_HIDE_CANCELLED, False)),
            delay_threshold=int(opts.get(CONF_DELAY_THRESHOLD, DEFAULT_DELAY_THRESHOLD)),
            scan_interval=max(
                MIN_SCAN_INTERVAL, int(opts.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))
            ),
        )

    @property
    def narrow(self) -> bool:
        """True if filters may drop most of what the API returns."""
        return bool(
            self.lines
            or self.directions
            or self.platforms
            or self.destinations
            or self.exclude_destinations
        )

    @property
    def limit(self) -> int:
        """How many events to request so that filtering still leaves enough."""
        if self.narrow:
            return 150
        return min(100, max(20, self.number * 3 + self.offset * 3))

    @property
    def mots(self) -> set[int] | None:
        if not self.products:
            return None
        return set().union(*(PRODUCT_MOTS.get(p, set()) for p in self.products))

    def matches(self, dep: Departure) -> bool:
        if self.products and dep.product not in self.products:
            return False
        if self.directions and dep.platform_id not in self.directions:
            return False
        if self.lines and norm_line(dep.line) not in self.lines:
            return False
        dest = dep.destination.casefold()
        if self.destinations and not any(d in dest for d in self.destinations):
            return False
        if self.exclude_destinations and any(d in dest for d in self.exclude_destinations):
            return False
        if self.platforms and norm_platform(dep.platform) not in self.platforms:
            return False
        return True

    def apply(
        self,
        departures: list[Departure],
        now: datetime,
        *,
        include_cancelled: bool | None = None,
    ) -> list[Departure]:
        """Filtered departures, soonest first, at most ``number``."""
        keep_cancelled = (
            not self.hide_cancelled if include_cancelled is None else include_cancelled
        )
        result = []
        for dep in sorted(departures, key=lambda d: d.time):
            if dep.minutes(now) < self.offset:
                continue
            if dep.cancelled and not keep_cancelled:
                continue
            if not self.matches(dep):
                continue
            result.append(dep)
            if len(result) >= self.number:
                break
        return result


@dataclass
class StopData:
    stop_name: str
    departures: list[Departure]
    directions: list[Direction]
    fetched_at: datetime


class PollingHealth:
    """Shared backoff, jitter and staleness logic for polling coordinators.

    Has no ``__init__``: mix it in before ``DataUpdateCoordinator`` and call
    ``_init_health()`` before the update interval is first set.
    """

    last_success: datetime | None
    _failures: int
    _jitter: float

    def _init_health(self) -> None:
        self.last_success = None
        self._failures = 0
        # Spread the polls of many installations instead of all hitting :00.
        self._jitter = random.uniform(0, 15)

    def _record_success(self, now: datetime) -> None:
        self._failures = 0
        self.last_success = now

    def _record_failure(self) -> None:
        self._failures += 1

    def _with_backoff(self, base: timedelta) -> timedelta:
        delay = base + timedelta(seconds=self._jitter)
        if self._failures:
            delay = min(delay * (2 ** min(self._failures, 4)), MAX_BACKOFF)
        return delay

    @property
    def fresh(self) -> bool:
        """Last good data is recent enough to keep showing it."""
        if self.last_success is None:
            return False
        if self.last_update_success:  # type: ignore[attr-defined]
            return True
        age = (datetime.now(timezone.utc) - self.last_success).total_seconds()
        return age < STALE_AFTER_SECONDS


class StopCoordinator(PollingHealth, DataUpdateCoordinator[StopData]):
    """Polls one stop once for all config entries that use it."""

    def __init__(self, hass: HomeAssistant, stop_id: str) -> None:
        self._init_health()
        super().__init__(
            hass,
            _LOGGER,
            config_entry=None,
            name=f"{DOMAIN} {stop_id}",
            update_interval=timedelta(seconds=DEFAULT_SCAN_INTERVAL),
        )
        self.stop_id = stop_id
        self.client = VrrClient(async_get_clientsession(hass))
        self.profiles: dict[str, Profile] = {}
        self._fetched_limit = 0
        self._fetched_mots: set[int] | None = set()

    # -- profile registry ---------------------------------------------------
    @callback
    def add_profile(self, entry_id: str, profile: Profile) -> None:
        self.profiles[entry_id] = profile
        self._set_interval()

    @callback
    def remove_profile(self, entry_id: str) -> None:
        self.profiles.pop(entry_id, None)
        self._set_interval()

    def covers(self, profile: Profile) -> bool:
        """Does the data we already have satisfy this profile's request?"""
        if self.data is None or not self.last_update_success:
            return False
        if profile.limit > self._fetched_limit:
            return False
        if self._fetched_mots is None:
            return True
        wanted = profile.mots
        return wanted is not None and wanted <= self._fetched_mots

    def _request(self) -> tuple[int, set[int] | None]:
        profiles = list(self.profiles.values()) or [Profile()]
        limit = max(p.limit for p in profiles)
        mots_list = [p.mots for p in profiles]
        mots = None if any(m is None for m in mots_list) else set().union(*mots_list)
        return limit, mots

    def _set_interval(self) -> None:
        base = min(
            (p.scan_interval for p in self.profiles.values()), default=DEFAULT_SCAN_INTERVAL
        )
        self.update_interval = self._with_backoff(timedelta(seconds=base))

    # -- polling ------------------------------------------------------------
    async def _async_update_data(self) -> StopData:
        limit, mots = self._request()
        try:
            stop_name, departures = await self.client.get_departures(
                self.stop_id, limit, mots
            )
        except StopNotFound as err:
            self._record_failure()
            self._set_interval()
            raise UpdateFailed(
                f"Stop {self.stop_id} is unknown to the VRR - remove and re-add it"
            ) from err
        except VrrApiError as err:
            self._record_failure()
            self._set_interval()
            raise UpdateFailed(str(err)) from err

        now = datetime.now(timezone.utc)
        self._record_success(now)
        self._set_interval()
        self._fetched_limit, self._fetched_mots = limit, mots
        return StopData(stop_name, departures, directions_from(departures), now)


def get_stop_coordinator(hass: HomeAssistant, stop_id: str) -> StopCoordinator:
    registry: dict[str, StopCoordinator] = hass.data.setdefault(DOMAIN, {})
    if stop_id not in registry:
        registry[stop_id] = StopCoordinator(hass, stop_id)
    return registry[stop_id]


async def async_release_stop_coordinator(
    hass: HomeAssistant, entry: ConfigEntry, coordinator: StopCoordinator
) -> None:
    coordinator.remove_profile(entry.entry_id)
    if not coordinator.profiles:
        await coordinator.async_shutdown()
        hass.data.get(DOMAIN, {}).pop(entry.data[CONF_STOP_ID], None)
