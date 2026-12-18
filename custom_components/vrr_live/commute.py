"""Commute (Pendelstrecke) settings and time window helpers."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import Journey, TripError, VrrApiError, VrrClient
from .coordinator import PollingHealth
from .const import (
    CONF_DESTINATION_ID,
    CONF_KIND,
    CONF_ORIGIN_ID,
    CONF_ORIGIN_TYPE,
    KIND_COMMUTE,
    DOMAIN,
    MIN_SCAN_INTERVAL_NO_WINDOW,
    CONF_ACCESS_TIME,
    CONF_CONNECTIONS,
    CONF_DELAY_THRESHOLD,
    CONF_IDLE_INTERVAL,
    CONF_LEAD_TIME,
    CONF_SCAN_INTERVAL,
    CONF_WINDOW_DAYS,
    CONF_WINDOW_END,
    CONF_WINDOW_START,
    DEFAULT_ACCESS_TIME_STOP,
    DEFAULT_COMMUTE_SCAN_INTERVAL,
    DEFAULT_CONNECTIONS,
    DEFAULT_DELAY_THRESHOLD,
    DEFAULT_IDLE_INTERVAL,
    DEFAULT_LEAD_TIME,
    MIN_IDLE_INTERVAL,
    MIN_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)
OUTSIDE_WINDOW_MARGIN = timedelta(seconds=5)
MIN_INTERVAL = timedelta(seconds=60)


def _parse_time(value: Any) -> time | None:
    if not value:
        return None
    if isinstance(value, time):
        return value
    return dt_util.parse_time(str(value))


@dataclass(frozen=True)
class CommuteSettings:
    """Parsed, clamped options of a commute entry."""

    access: int
    connections: int
    lead: int
    threshold: int
    scan_interval: int
    days: frozenset[int]
    start: time | None
    end: time | None
    idle_interval: int

    @classmethod
    def from_options(cls, opts: dict, origin_type: str) -> CommuteSettings:
        default_access = DEFAULT_ACCESS_TIME_STOP if origin_type == "stop" else 0
        idle = int(opts.get(CONF_IDLE_INTERVAL, DEFAULT_IDLE_INTERVAL))
        if idle > 0:
            idle = max(idle, MIN_IDLE_INTERVAL)
        return cls(
            access=int(opts.get(CONF_ACCESS_TIME, default_access)),
            connections=int(opts.get(CONF_CONNECTIONS, DEFAULT_CONNECTIONS)),
            lead=max(1, int(opts.get(CONF_LEAD_TIME, DEFAULT_LEAD_TIME))),
            threshold=int(opts.get(CONF_DELAY_THRESHOLD, DEFAULT_DELAY_THRESHOLD)),
            scan_interval=max(
                MIN_SCAN_INTERVAL,
                int(opts.get(CONF_SCAN_INTERVAL, DEFAULT_COMMUTE_SCAN_INTERVAL)),
            ),
            days=frozenset(int(d) for d in opts.get(CONF_WINDOW_DAYS) or []),
            start=_parse_time(opts.get(CONF_WINDOW_START)),
            end=_parse_time(opts.get(CONF_WINDOW_END)),
            idle_interval=idle,
        )

    @property
    def has_window(self) -> bool:
        return bool(self.days) and self.start is not None and self.end is not None


def in_window(now_local: datetime, days: frozenset[int], start: time, end: time) -> bool:
    """Whether now lies in the window; end is exclusive, end <= start spans midnight."""
    t = now_local.time()
    if start < end:
        return now_local.weekday() in days and start <= t < end
    return (now_local.weekday() in days and t >= start) or (
        (now_local.weekday() - 1) % 7 in days and t < end
    )


def next_window_start(now_local: datetime, days: frozenset[int], start: time) -> datetime:
    """First window start strictly after now_local."""
    today: date = now_local.date()
    for offset in range(8):
        d = today + timedelta(days=offset)
        if d.weekday() not in days:
            continue
        candidate = datetime.combine(d, start, tzinfo=now_local.tzinfo)
        if candidate > now_local:
            return candidate
    raise ValueError("days must not be empty")


@dataclass
class CommuteState:
    """Evaluation result for the next reachable connection."""

    current: Journey | None
    leave_at: datetime | None
    leave_now: bool
    problems: list[dict[str, Any]]
    connections: list[dict[str, Any]]


def delay_tight_transfers(journey: Journey) -> list[str]:
    """Transfer stops that became tight (< 2 min) only because of delays."""
    out: list[str] = []
    for prev, nxt in zip(journey.legs, journey.legs[1:]):
        if nxt.mode == "walk":
            continue
        if not (prev.arrival and nxt.departure and prev.arrival_planned and nxt.departure_planned):
            continue
        real = (nxt.departure - prev.arrival).total_seconds() / 60
        planned = (nxt.departure_planned - prev.arrival_planned).total_seconds() / 60
        if real < 2 and planned >= 2:
            out.append(nxt.origin)
    return out


def _better(new: Journey, kept: Journey) -> bool:
    """Of two journeys with the same departure: running beats cancelled, then earliest arrival."""
    new_cancelled = new.as_dict()["cancelled"]
    kept_cancelled = kept.as_dict()["cancelled"]
    if new_cancelled != kept_cancelled:
        return kept_cancelled
    return new.arrival is not None and (kept.arrival is None or new.arrival < kept.arrival)


def evaluate(
    journeys: list[Journey],
    now: datetime,
    *,
    access: int,
    lead: int,
    threshold: int,
    count: int,
) -> CommuteState:
    """Pick the next reachable, non-cancelled connection and report problems."""
    best: dict[datetime, Journey] = {}
    for j in journeys:
        dep = j.departure
        if dep is None:
            continue
        kept = best.get(dep)
        if kept is None or _better(j, kept):
            best[dep] = j

    walk = timedelta(minutes=access)
    candidates = sorted(
        (j for dep, j in best.items() if dep - walk >= now),
        key=lambda j: j.departure,
    )

    problems: list[dict[str, Any]] = []
    current: Journey | None = None
    for j in candidates:
        if j.as_dict()["cancelled"] is False:
            current = j
            break
        problems.append({"type": "cancelled_skipped", "departure": j.departure.isoformat()})

    connections = [
        {**j.as_dict(), "leave_at": (j.departure - walk).isoformat()}
        for j in candidates[:count]
    ]

    if current is None:
        return CommuteState(None, None, False, problems, connections)

    leave_at = current.departure - walk
    leave_now = timedelta(0) <= leave_at - now <= timedelta(minutes=lead)
    info = current.as_dict()
    if info["max_delay"] >= threshold:
        problems.append({"type": "delay", "delay": info["max_delay"]})
    tight = delay_tight_transfers(current)
    if tight:
        problems.append({"type": "tight_transfer", "at": tight})
    return CommuteState(current, leave_at, leave_now, problems, connections)


@dataclass
class CommuteData:
    """Raw journeys of the last successful fetch."""

    journeys: list[Journey]
    fetched_at: datetime


class CommuteCoordinator(PollingHealth, DataUpdateCoordinator[CommuteData]):
    """Polls trips of one commute and schedules its own next run."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, settings: CommuteSettings
    ) -> None:
        self._init_health()
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} commute {entry.entry_id}",
            update_interval=timedelta(seconds=settings.scan_interval),
        )
        self.settings = settings
        self.origin_id: str = entry.data[CONF_ORIGIN_ID]
        self.destination_id: str = entry.data[CONF_DESTINATION_ID]
        self.client = VrrClient(async_get_clientsession(hass))

    @property
    def fresh(self) -> bool:
        """Keep the last trips after a failed poll while one of them is still catchable.

        Commute polls are minutes apart, so the stop entries' fixed 5-minute
        tolerance would drop still-valid connections after a single error.
        """
        if self.last_success is None or self.data is None:
            return False
        if self.last_update_success:
            return True
        cutoff = dt_util.utcnow() + timedelta(minutes=self.settings.access)
        return any(j.departure and j.departure >= cutoff for j in self.data.journeys)

    def in_window(self, now: datetime | None = None) -> bool:
        s = self.settings
        if not s.has_window:
            return True
        local = dt_util.as_local(now or dt_util.now())
        return in_window(local, s.days, s.start, s.end)

    def _set_interval(self, now: datetime, journeys: list[Journey]) -> None:
        s = self.settings
        if not self.in_window(now):
            # Margin keeps the poll inside the window; jitter spreads installations.
            until = (
                dt_util.as_utc(next_window_start(dt_util.as_local(now), s.days, s.start))
                - now
                + OUTSIDE_WINDOW_MARGIN
                + timedelta(seconds=self._jitter)
            )
            if s.idle_interval > 0:
                until = min(timedelta(seconds=s.idle_interval), until)
            self.update_interval = until
            return

        base = timedelta(
            seconds=s.scan_interval
            if s.has_window
            else max(s.scan_interval, MIN_SCAN_INTERVAL_NO_WINDOW)
        )
        interval = self._with_backoff(base)
        deps = [j.departure for j in journeys if j.departure]
        if self._failures == 0 and deps:
            last = max(deps) - timedelta(minutes=s.access)
            if last > now:  # all leave times past -> stale result, keep base interval
                interval = min(interval, max(last - now, MIN_INTERVAL))
        self.update_interval = interval

    async def _async_update_data(self) -> CommuteData:
        now = dt_util.utcnow()
        s = self.settings
        try:
            journeys = await self.client.plan_trip(
                self.origin_id,
                self.destination_id,
                when=now + timedelta(minutes=s.access),
                arrive_by=False,
                count=min(s.connections + 2, 8),
            )
        except TripError as err:
            _LOGGER.debug("No trip found for %s: %s", self.name, err)
            journeys = []
        except VrrApiError as err:
            if self.in_window(now):  # failures outside the window must not inflate backoff
                self._record_failure()
            self._set_interval(now, self.data.journeys if self.data else [])
            raise UpdateFailed(str(err)) from err

        self._record_success(now)
        self._set_interval(now, journeys)
        return CommuteData(journeys, now)


PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR]


def is_commute(entry: ConfigEntry) -> bool:
    return entry.data.get(CONF_KIND) == KIND_COMMUTE


@dataclass
class CommuteEntryData:
    coordinator: CommuteCoordinator
    settings: CommuteSettings


async def async_setup_commute_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Build settings and coordinator; raises ConfigEntryNotReady if the first poll fails."""
    settings = CommuteSettings.from_options(dict(entry.options), entry.data[CONF_ORIGIN_TYPE])
    coordinator = CommuteCoordinator(hass, entry, settings)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = CommuteEntryData(coordinator, settings)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)


async def async_unload_commute_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    # DataUpdateCoordinator shuts itself down via its config_entry.
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
