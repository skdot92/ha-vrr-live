"""Config flow: search a stop → pick it → pick direction(s). Filters live in options."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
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

from .api import PRODUCTS, Direction, Stop, VrrApiError, VrrClient, directions_from, _line_sort
from .const import (
    CONF_DELAY_THRESHOLD,
    CONF_DESTINATIONS,
    CONF_DIRECTIONS,
    CONF_EXCLUDE_DESTINATIONS,
    CONF_HIDE_CANCELLED,
    CONF_LINES,
    CONF_NUMBER,
    CONF_OFFSET,
    CONF_PRODUCTS,
    CONF_SCAN_INTERVAL,
    CONF_STOP_ID,
    CONF_STOP_NAME,
    DEFAULT_DELAY_THRESHOLD,
    DEFAULT_NUMBER,
    DEFAULT_OFFSET,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MIN_SCAN_INTERVAL,
)

CONF_QUERY = "query"
CONF_NAME = "name"
DISCOVERY_LIMIT = 150


async def _discover(client: VrrClient, stop_id: str) -> tuple[list[Direction], list[str]]:
    """Directions (stop sides) and lines currently served at a stop."""
    _, departures = await client.get_departures(stop_id, DISCOVERY_LIMIT)
    lines = sorted({d.line for d in departures}, key=_line_sort)
    return directions_from(departures), lines


def _direction_options(directions: list[Direction], selected: list[str]) -> list[SelectOptionDict]:
    options = [SelectOptionDict(value=d.id, label=d.label) for d in directions]
    known = {d.id for d in directions}
    # Keep earlier choices selectable even if nothing leaves there right now.
    options += [SelectOptionDict(value=s, label=s) for s in selected if s not in known]
    return options


# Stop names that mean nothing without their town ("Rathaus" exists everywhere).
_GENERIC_STOPS = {
    "hauptbahnhof", "hbf", "bahnhof", "bf", "rathaus", "markt", "marktplatz", "busbahnhof",
    "zob", "kirche", "friedhof", "schule", "post", "mitte", "zentrum", "stadtmitte",
}


def _short_stop(name: str) -> str:
    """'Wetter (Ruhr), Heilkenstr.' -> 'Heilkenstr.'; keeps the town for generic names."""
    town, sep, stop = name.partition(", ")
    if not sep:
        return name
    if stop.rstrip(".").casefold() in _GENERIC_STOPS:
        return f"{town} {stop}"
    return stop


def _title(stop: str, directions: list[Direction], selected: list[str]) -> str:
    """Short default name, e.g. 'Heilkenstr. → Herdecke Herrentisch'.

    It becomes the device name and thus part of every entity id, so keep it
    short: stop without its town plus the main destination of the first
    chosen direction. Without a direction the full stop name is used.
    """
    chosen = [d for d in directions if d.id in selected and d.destinations]
    if not chosen:
        return stop
    return f"{_short_stop(stop)} → {chosen[0].destinations[0]}"


def _same_options(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    """Equal options, ignoring the order of the chosen directions."""

    def norm(opts: Mapping[str, Any]) -> dict[str, Any]:
        return {**opts, CONF_DIRECTIONS: sorted(opts.get(CONF_DIRECTIONS) or [])}

    return norm(a) == norm(b)


class VrrLiveConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1
    MINOR_VERSION = 2

    def __init__(self) -> None:
        self._stops: dict[str, Stop] = {}
        self._stop: Stop | None = None
        self._directions: list[Direction] = []

    def _client(self) -> VrrClient:
        return VrrClient(async_get_clientsession(self.hass))

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                stops = await self._client().search_stops(user_input[CONF_QUERY])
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
            self._stop = self._stops[user_input[CONF_STOP_ID]]
            return await self.async_step_direction()
        options = [
            SelectOptionDict(
                value=s.id,
                label=f"{s.name} ({', '.join(s.products)})" if s.products else s.name,
            )
            for s in self._stops.values()
        ]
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

    async def async_step_direction(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        assert self._stop is not None
        errors: dict[str, str] = {}
        if user_input is not None:
            selected = user_input.get(CONF_DIRECTIONS) or []
            title = (user_input.get(CONF_NAME) or "").strip() or _title(
                self._stop.name, self._directions, selected
            )
            options = {CONF_NUMBER: DEFAULT_NUMBER, CONF_DIRECTIONS: selected}
            # The same stop may be added several times (one entry per direction
            # or filter), so there is no unique_id. Only an exact copy of an
            # existing entry is refused.
            if any(
                e.data.get(CONF_STOP_ID) == self._stop.id and _same_options(e.options, options)
                for e in self._async_current_entries(include_ignore=False)
            ):
                return self.async_abort(reason="already_configured")
            return self.async_create_entry(
                title=title,
                data={CONF_STOP_ID: self._stop.id, CONF_STOP_NAME: self._stop.name},
                options=options,
            )

        try:
            self._directions, _ = await _discover(self._client(), self._stop.id)
        except VrrApiError:
            errors["base"] = "cannot_connect"
            self._directions = []

        schema: dict = {}
        if self._directions:
            schema[vol.Optional(CONF_DIRECTIONS)] = SelectSelector(
                SelectSelectorConfig(
                    options=_direction_options(self._directions, []),
                    multiple=True,
                    mode=SelectSelectorMode.LIST,
                )
            )
        schema[vol.Optional(CONF_NAME)] = TextSelector()
        return self.async_show_form(
            step_id="direction",
            data_schema=vol.Schema(schema),
            errors=errors,
            description_placeholders={"stop": self._stop.name},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> VrrLiveOptionsFlow:
        return VrrLiveOptionsFlow()


class VrrLiveOptionsFlow(OptionsFlowWithReload):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            # Cleared fields are omitted by the frontend – that means "no filter".
            return self.async_create_entry(data=user_input)

        opts = dict(self.config_entry.options)
        client = VrrClient(async_get_clientsession(self.hass))
        try:
            directions, lines = await _discover(client, self.config_entry.data[CONF_STOP_ID])
        except VrrApiError:
            directions, lines = [], []
        selected_dirs = list(opts.get(CONF_DIRECTIONS) or [])
        selected_lines = opts.get(CONF_LINES) or []
        if isinstance(selected_lines, str):  # v0.1 stored a comma-separated string
            selected_lines = [l.strip() for l in selected_lines.split(",") if l.strip()]
            opts[CONF_LINES] = selected_lines
        line_options = lines + [l for l in selected_lines if l not in lines]

        schema = vol.Schema(
            {
                vol.Required(CONF_NUMBER, default=DEFAULT_NUMBER): NumberSelector(
                    NumberSelectorConfig(min=1, max=30, mode=NumberSelectorMode.BOX)
                ),
                vol.Optional(CONF_DIRECTIONS): SelectSelector(
                    SelectSelectorConfig(
                        options=_direction_options(directions, selected_dirs),
                        multiple=True,
                        mode=SelectSelectorMode.LIST,
                    )
                ),
                vol.Optional(CONF_LINES): SelectSelector(
                    SelectSelectorConfig(
                        options=line_options,
                        multiple=True,
                        custom_value=True,
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(CONF_PRODUCTS): SelectSelector(
                    SelectSelectorConfig(
                        options=PRODUCTS,
                        multiple=True,
                        mode=SelectSelectorMode.DROPDOWN,
                        translation_key="products",
                    )
                ),
                vol.Optional(CONF_DESTINATIONS): TextSelector(),
                vol.Optional(CONF_EXCLUDE_DESTINATIONS): TextSelector(),
                vol.Required(CONF_OFFSET, default=DEFAULT_OFFSET): NumberSelector(
                    NumberSelectorConfig(
                        min=0, max=120, unit_of_measurement="min", mode=NumberSelectorMode.BOX
                    )
                ),
                vol.Required(CONF_HIDE_CANCELLED, default=False): BooleanSelector(),
                vol.Required(
                    CONF_DELAY_THRESHOLD, default=DEFAULT_DELAY_THRESHOLD
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=1, max=60, unit_of_measurement="min", mode=NumberSelectorMode.BOX
                    )
                ),
                vol.Required(CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_SCAN_INTERVAL,
                        max=3600,
                        unit_of_measurement="s",
                        mode=NumberSelectorMode.BOX,
                    )
                ),
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(schema, opts),
        )
