"""Departure sensor for VRR Live."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import VrrConfigEntry
from .const import CONF_STOP_ID, CONF_STOP_NAME, DOMAIN
from .coordinator import VrrCoordinator

ICONS = {
    "longdistance": "mdi:train",
    "regional": "mdi:train",
    "train": "mdi:train",
    "sbahn": "mdi:subway-variant",
    "ubahn": "mdi:subway",
    "tram": "mdi:tram",
    "schwebebahn": "mdi:gondola",
    "bus": "mdi:bus",
    "ondemand": "mdi:bus-clock",
    "sev": "mdi:bus-alert",
    "ferry": "mdi:ferry",
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VrrConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([VrrDepartureSensor(entry.runtime_data, entry)])


class VrrDepartureSensor(CoordinatorEntity[VrrCoordinator], SensorEntity):
    """State = minutes until the next (filtered) departure."""

    _attr_has_entity_name = True
    _attr_translation_key = "departures"
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_attribution = "Daten: Verkehrsverbund Rhein-Ruhr (VRR), efa.vrr.de"
    # Keep the recorder database small; the list changes every poll.
    _unrecorded_attributes = frozenset({"departures"})

    def __init__(self, coordinator: VrrCoordinator, entry: VrrConfigEntry) -> None:
        super().__init__(coordinator)
        stop_id = entry.data[CONF_STOP_ID]
        self._attr_unique_id = f"{stop_id}_{entry.entry_id}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.data.get(CONF_STOP_NAME, stop_id),
            manufacturer="VRR",
            model="Haltestelle",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url="https://haltestellenmonitor.vrr.de/",
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        # Count minutes down between API polls.
        self.async_on_remove(
            async_track_time_interval(self.hass, self._tick, timedelta(seconds=30))
        )

    @callback
    def _tick(self, _now: datetime) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> int | None:
        deps = self.coordinator.filtered()
        return max(deps[0].minutes(), 0) if deps else None

    @property
    def icon(self) -> str:
        deps = self.coordinator.filtered()
        return ICONS.get(deps[0].product, "mdi:bus-clock") if deps else "mdi:bus-clock"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        c = self.coordinator
        return {
            "stop_id": c.stop_id,
            "stop_name": c.data.stop_name if c.data else None,
            "offset": c.offset,
            "departures": [d.as_dict(now) for d in c.filtered(now)],
        }
