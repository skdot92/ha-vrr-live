"""Config flow for VRR Live: search a stop, pick it, then tune filters in options."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)

from .api import PRODUCTS, Stop, VrrApiError, VrrClient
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
    CONF_STOP_NAME,
    DEFAULT_NUMBER,
    DEFAULT_OFFSET,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MIN_SCAN_INTERVAL,
)

CONF_QUERY = "query"


class VrrLiveConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._stops: dict[str, Stop] = {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            client = VrrClient(async_get_clientsession(self.hass))
            try:
                stops = await client.search_stops(user_input[CONF_QUERY])
            except VrrApiError:
                errors["base"] = "cannot_connect"
            else:
                if not stops:
                    errors[CONF_QUERY] = "no_stops"
                else:
                    self._stops = {s.id: s for s in stops[:25]}
                    return await self.async_step_stop()
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required(CONF_QUERY): TextSelector()}),
            errors=errors,
        )

    async def async_step_stop(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            stop = self._stops[user_input[CONF_STOP_ID]]
            # Same stop may be added several times with different filters,
            # so no unique_id/abort here.
            return self.async_create_entry(
                title=stop.name,
                data={CONF_STOP_ID: stop.id, CONF_STOP_NAME: stop.name},
                options={CONF_NUMBER: DEFAULT_NUMBER},
            )
        options = [SelectOptionDict(value=s.id, label=s.name) for s in self._stops.values()]
        return self.async_show_form(
            step_id="stop",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_STOP_ID, default=options[0]["value"]): SelectSelector(
                        SelectSelectorConfig(options=options, mode=SelectSelectorMode.LIST)
                    )
                }
            ),
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return VrrLiveOptionsFlow()


class VrrLiveOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        o = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Required(CONF_NUMBER, default=o.get(CONF_NUMBER, DEFAULT_NUMBER)): NumberSelector(
                    NumberSelectorConfig(min=1, max=30, mode=NumberSelectorMode.BOX)
                ),
                vol.Optional(CONF_PRODUCTS, default=o.get(CONF_PRODUCTS, [])): SelectSelector(
                    SelectSelectorConfig(
                        options=PRODUCTS,
                        multiple=True,
                        mode=SelectSelectorMode.DROPDOWN,
                        translation_key="products",
                    )
                ),
                vol.Optional(CONF_LINES, default=o.get(CONF_LINES, "")): TextSelector(),
                vol.Optional(CONF_DESTINATIONS, default=o.get(CONF_DESTINATIONS, "")): TextSelector(),
                vol.Optional(CONF_PLATFORMS, default=o.get(CONF_PLATFORMS, "")): TextSelector(),
                vol.Required(CONF_OFFSET, default=o.get(CONF_OFFSET, DEFAULT_OFFSET)): NumberSelector(
                    NumberSelectorConfig(
                        min=0, max=120, unit_of_measurement="min", mode=NumberSelectorMode.BOX
                    )
                ),
                vol.Required(
                    CONF_HIDE_CANCELLED, default=o.get(CONF_HIDE_CANCELLED, False)
                ): BooleanSelector(),
                vol.Required(
                    CONF_SCAN_INTERVAL, default=o.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_SCAN_INTERVAL,
                        max=3600,
                        unit_of_measurement="s",
                        mode=NumberSelectorMode.BOX,
                    )
                ),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
