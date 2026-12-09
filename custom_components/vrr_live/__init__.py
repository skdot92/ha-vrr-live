"""VRR Live – real-time departures for stops in the Verkehrsverbund Rhein-Ruhr."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.typing import ConfigType

from .api import VERSION
from .commute import async_setup_commute_entry, async_unload_commute_entry, is_commute
from .services import async_register_services
from .const import CARD_URL, CONF_STOP_ID, DOMAIN
from .coordinator import (
    Profile,
    StopCoordinator,
    async_release_stop_coordinator,
    get_stop_coordinator,
)

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


@dataclass
class VrrEntryData:
    coordinator: StopCoordinator
    profile: Profile


type VrrConfigEntry = ConfigEntry[VrrEntryData]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the trip actions and serve the bundled Lovelace cards."""
    async_register_services(hass)
    if hass.http is not None:
        card = Path(__file__).parent / "frontend" / "vrr-live-card.js"
        await hass.http.async_register_static_paths(
            [StaticPathConfig(CARD_URL, str(card), True)]
        )
        add_extra_js_url(hass, f"{CARD_URL}?v={VERSION}")
    return True


async def async_setup_entry(hass: HomeAssistant, entry: VrrConfigEntry) -> bool:
    if is_commute(entry):
        await async_setup_commute_entry(hass, entry)
        return True
    coordinator = get_stop_coordinator(hass, entry.data[CONF_STOP_ID])
    profile = Profile.from_options(dict(entry.options))
    coordinator.add_profile(entry.entry_id, profile)

    if not coordinator.covers(profile):
        await coordinator.async_refresh()
    if coordinator.data is None:
        await async_release_stop_coordinator(hass, entry, coordinator)
        raise ConfigEntryNotReady(str(coordinator.last_exception))

    entry.runtime_data = VrrEntryData(coordinator, profile)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: VrrConfigEntry) -> bool:
    if is_commute(entry):
        return await async_unload_commute_entry(hass, entry)
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await async_release_stop_coordinator(hass, entry, entry.runtime_data.coordinator)
    return unloaded


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """v0.1 used '<stop_id>_<entry_id>' as unique id; v0.2 uses the entry id only."""
    if is_commute(entry):
        return True
    if entry.version > 1:
        return False
    if entry.minor_version < 2:
        old = f"{entry.data[CONF_STOP_ID]}_{entry.entry_id}"

        @callback
        def _migrate(reg_entry: er.RegistryEntry) -> dict | None:
            if reg_entry.unique_id == old:
                return {"new_unique_id": f"{entry.entry_id}_departures"}
            return None

        await er.async_migrate_entries(hass, entry.entry_id, _migrate)
        hass.config_entries.async_update_entry(entry, minor_version=2)
    return True
