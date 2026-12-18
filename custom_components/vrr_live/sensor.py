"""Departure sensors for VRR Live."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import VrrConfigEntry
from .api import Departure
from .commute import is_commute
from .commute_entities import sensors as commute_sensors
from .entity import VrrEntity

PARALLEL_UPDATES = 0

ICONS = {
    "longdistance": "mdi:train",
    "regional": "mdi:train",
    "train": "mdi:train",
    "sbahn": "mdi:subway-variant",
    "ubahn": "mdi:subway",
    "tram": "mdi:tram",
    "schwebebahn": "mdi:gondola",
    "bus": "mdi:bus",
    "ondemand": "mdi:taxi",
    "sev": "mdi:bus-alert",
    "ferry": "mdi:ferry",
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VrrConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    if is_commute(entry):
        async_add_entities(commute_sensors(entry))
        return
    data = entry.runtime_data
    async_add_entities(
        [
            DeparturesSensor(data.coordinator, data.profile, entry, "departures"),
            NextDepartureSensor(data.coordinator, data.profile, entry, "next_departure"),
        ]
    )


def _next(deps: list[Departure]) -> Departure | None:
    return next((d for d in deps if not d.cancelled), None)


class DeparturesSensor(VrrEntity, SensorEntity):
    """State = minutes until the next departure that actually runs (plain number)."""

    # No unit / device class on purpose: HA would draw a sawtooth history
    # graph. Without them the state is shown as text (still an integer for
    # templates); use the next-departure timestamp sensor for automations.
    # Keep the recorder small; the list changes every poll.
    _unrecorded_attributes = frozenset({"departures", "directions", "fetched_at"})

    def _compute(self, now: datetime) -> Any:
        shown = self.departures(now)
        nxt = _next(self.departures(now, include_cancelled=False))
        self._attr_native_value = max(nxt.minutes(now), 0) if nxt else None
        self._attr_icon = ICONS.get(nxt.product, "mdi:bus-clock") if nxt else "mdi:bus-clock"

        data = self.coordinator.data
        directions = []
        if data:
            wanted = self.profile.directions or {d.platform_id for d in shown}
            directions = [
                {"id": d.id, "platform": d.platform, "destinations": d.destinations[:4]}
                for d in data.directions
                if d.id in wanted
            ]
        self._attr_extra_state_attributes = {
            "stop_id": self.coordinator.stop_id,
            "stop_name": data.stop_name if data else None,
            "direction": " / ".join(
                ", ".join(d["destinations"][:2]) for d in directions
            )
            if self.profile.directions
            else None,
            "offset": self.profile.offset,
            "fetched_at": data.fetched_at.isoformat() if data else None,
            "directions": directions,
            "departures": [d.as_dict(now) for d in shown],
        }
        return (
            self._attr_native_value,
            tuple((d.line, d.destination, d.time, d.cancelled, d.platform, d.minutes(now)) for d in shown),
        )


class NextDepartureSensor(VrrEntity, SensorEntity):
    """Timestamp of the next departure that actually runs – handy for automations."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def _compute(self, now: datetime) -> Any:
        nxt = _next(self.departures(now, include_cancelled=False))
        self._attr_native_value = nxt.time if nxt else None
        self._attr_icon = ICONS.get(nxt.product, "mdi:clock-outline") if nxt else "mdi:clock-outline"
        self._attr_extra_state_attributes = (
            {
                "line": nxt.line,
                "destination": nxt.destination,
                "direction": nxt.destination,
                "platform": nxt.platform,
                "platform_changed": nxt.platform_changed,
                "planned": nxt.planned.isoformat(),
                "delay": nxt.delay,
                "delay_reason": nxt.delay_reason,
            }
            if nxt
            else {}
        )
        return (self._attr_native_value, tuple(self._attr_extra_state_attributes.items()))
