"""'Problem' binary sensor: a cancelled or clearly late departure is coming up."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import VrrConfigEntry
from .commute import is_commute
from .commute_entities import binary_sensors as commute_binary_sensors
from .entity import VrrEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VrrConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    if is_commute(entry):
        async_add_entities(commute_binary_sensors(entry))
        return
    data = entry.runtime_data
    async_add_entities([ProblemSensor(data.coordinator, data.profile, entry, "problem")])


class ProblemSensor(VrrEntity, BinarySensorEntity):
    """On if one of the next filtered departures is cancelled or late ≥ threshold."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _unrecorded_attributes = frozenset({"problems"})

    def _compute(self, now: datetime) -> Any:
        threshold = self.profile.delay_threshold
        problems = [
            {
                "line": d.line,
                "destination": d.destination,
                "planned": d.planned.isoformat(),
                "delay": d.delay,
                "cancelled": d.cancelled,
                "reason": d.delay_reason or (d.infos[0] if d.infos else None),
            }
            for d in self.departures(now, include_cancelled=True)
            if d.cancelled or (d.delay is not None and d.delay >= threshold)
        ]
        self._attr_is_on = bool(problems)
        self._attr_extra_state_attributes = {
            "delay_threshold": threshold,
            "problems": problems,
        }
        return (self._attr_is_on, tuple(tuple(p.values()) for p in problems))
