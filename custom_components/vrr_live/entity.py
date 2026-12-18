"""Base entity: follows the shared stop coordinator, recomputes on a short tick."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import ATTRIBUTION, Departure
from .const import CONF_STOP_ID, DOMAIN
from .coordinator import Profile, StopCoordinator

TICK = timedelta(seconds=15)


class TickMixin:
    """Recompute on every coordinator update and on a short tick; write only on change.

    Mix in before ``CoordinatorEntity``. Subclasses implement ``_compute``.
    """

    _fingerprint: Any = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._recompute(datetime.now(timezone.utc))
        # Minutes count down between polls; only write when something changed.
        self.async_on_remove(async_track_time_interval(self.hass, self._tick, TICK))

    @callback
    def _tick(self, now: datetime) -> None:
        if self._recompute(datetime.now(timezone.utc)):
            self.async_write_ha_state()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._recompute(datetime.now(timezone.utc))
        self.async_write_ha_state()

    def _recompute(self, now: datetime) -> bool:
        """Update _attr_* from the data; return True if the state changed."""
        # Availability is part of the state, so a tick also writes the switch to stale.
        fingerprint = (self.available, self._compute(now))
        changed = fingerprint != self._fingerprint
        self._fingerprint = fingerprint
        return changed

    def _compute(self, now: datetime) -> Any:  # pragma: no cover - abstract
        raise NotImplementedError


class VrrEntity(TickMixin, CoordinatorEntity[StopCoordinator]):
    _attr_has_entity_name = True
    _attr_attribution = ATTRIBUTION

    def __init__(self, coordinator: StopCoordinator, profile: Profile, entry, key: str) -> None:
        super().__init__(coordinator)
        self.profile = profile
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="VRR (inoffiziell / unofficial)",
            model=entry.data[CONF_STOP_ID],
            entry_type=DeviceEntryType.SERVICE,
            configuration_url="https://haltestellenmonitor.vrr.de/",
        )

    @property
    def available(self) -> bool:
        return self.coordinator.data is not None and self.coordinator.fresh

    def departures(self, now: datetime, **kw) -> list[Departure]:
        data = self.coordinator.data
        return self.profile.apply(data.departures, now, **kw) if data else []
