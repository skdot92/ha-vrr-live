"""Entities of a commute (Pendelstrecke) entry."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTime
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import ATTRIBUTION
from .commute import CommuteCoordinator, CommuteSettings, CommuteState, evaluate
from .const import CONF_DESTINATION_NAME, CONF_ORIGIN_NAME, DOMAIN
from .entity import TickMixin


class CommuteEntity(TickMixin, CoordinatorEntity[CommuteCoordinator]):
    _attr_has_entity_name = True
    _attr_attribution = ATTRIBUTION

    def __init__(
        self, coordinator: CommuteCoordinator, settings: CommuteSettings, entry: ConfigEntry, key: str
    ) -> None:
        super().__init__(coordinator)
        self.settings = settings
        self._entry = entry
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="VRR (inoffiziell / unofficial)",
            model=f"{entry.data[CONF_ORIGIN_NAME]} → {entry.data[CONF_DESTINATION_NAME]}",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def available(self) -> bool:
        return self.coordinator.data is not None and self.coordinator.fresh

    def commute_state(self, now: datetime) -> CommuteState:
        data = self.coordinator.data
        s = self.settings
        return evaluate(
            data.journeys if data else [],
            now,
            access=s.access,
            lead=s.lead,
            threshold=s.threshold,
            count=s.connections,
        )


def _rides(state: CommuteState) -> list[str]:
    if state.current is None:
        return []
    return [l.line for l in state.current.legs if l.mode != "walk" and l.line]


class LeaveAtSensor(CommuteEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _unrecorded_attributes = frozenset({"connections", "summary", "origin", "destination"})

    def _compute(self, now: datetime) -> Any:
        st = self.commute_state(now)
        in_window = self.coordinator.in_window(now)
        self._attr_native_value = st.leave_at
        self._attr_extra_state_attributes = {
            "connections": st.connections,
            "summary": " → ".join(_rides(st)) or None,
            "access_time": self.settings.access,
            "in_window": in_window,
            "origin": self._entry.data[CONF_ORIGIN_NAME],
            "destination": self._entry.data[CONF_DESTINATION_NAME],
        }
        return (
            st.leave_at,
            in_window,
            tuple((c["departure"], c["arrival"], c["max_delay"], c["cancelled"]) for c in st.connections),
        )


class ArrivalSensor(CommuteEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def _compute(self, now: datetime) -> Any:
        cur = self.commute_state(now).current
        self._attr_native_value = cur.arrival if cur else None
        planned = cur.legs[-1].arrival_planned if cur and cur.legs else None
        delay = (
            round((cur.arrival - planned).total_seconds() / 60)
            if cur and cur.arrival and planned
            else None
        )
        self._attr_extra_state_attributes = {
            "planned": planned.isoformat() if planned else None,
            "delay": delay,
        }
        return (self._attr_native_value, planned, delay)


class DurationSensor(CommuteEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES

    def _compute(self, now: datetime) -> Any:
        cur = self.commute_state(now).current
        info = cur.as_dict() if cur else None
        self._attr_native_value = info["duration"] if info else None
        self._attr_extra_state_attributes = {"interchanges": cur.interchanges if cur else None}
        return (self._attr_native_value, self._attr_extra_state_attributes["interchanges"])


class LeaveNowSensor(CommuteEntity, BinarySensorEntity):
    _attr_icon = "mdi:walk"

    def _compute(self, now: datetime) -> Any:
        st = self.commute_state(now)
        rides = _rides(st)
        in_window = self.coordinator.in_window(now)
        self._attr_is_on = bool(st.leave_now and in_window)
        self._attr_extra_state_attributes = {
            "leave_at": st.leave_at.isoformat() if st.leave_at else None,
            "line": rides[0] if rides else None,
        }
        return (
            self._attr_is_on,
            in_window,
            st.leave_at,
            self._attr_extra_state_attributes["line"],
        )


class CommuteDisruptionSensor(CommuteEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _unrecorded_attributes = frozenset({"problems"})

    def _compute(self, now: datetime) -> Any:
        problems = self.commute_state(now).problems
        self._attr_is_on = bool(problems)
        self._attr_extra_state_attributes = {"problems": problems}
        return (self._attr_is_on, repr(problems))


def sensors(entry: ConfigEntry) -> list[SensorEntity]:
    d = entry.runtime_data
    return [
        LeaveAtSensor(d.coordinator, d.settings, entry, "leave_at"),
        ArrivalSensor(d.coordinator, d.settings, entry, "arrival"),
        DurationSensor(d.coordinator, d.settings, entry, "duration"),
    ]


def binary_sensors(entry: ConfigEntry) -> list[BinarySensorEntity]:
    d = entry.runtime_data
    return [
        LeaveNowSensor(d.coordinator, d.settings, entry, "leave_now"),
        CommuteDisruptionSensor(d.coordinator, d.settings, entry, "disruption"),
    ]
