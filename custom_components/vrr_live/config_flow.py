"""Config flow: search a stop → pick it → pick direction(s). Filters live in options."""

from __future__ import annotations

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
    TimeSelector,
)

from .api import PRODUCTS, Direction, Location, Stop, VrrApiError, VrrClient, directions_from, _line_sort
from .commute import is_commute
from .const import (
    COMMUTE_ORIGIN_TYPES,
    CONF_ACCESS_TIME,
    CONF_CONNECTIONS,
    CONF_IDLE_INTERVAL,
    CONF_LEAD_TIME,
    CONF_WINDOW_DAYS,
    CONF_WINDOW_END,
    CONF_WINDOW_START,
    DEFAULT_ACCESS_TIME_STOP,
    DEFAULT_COMMUTE_SCAN_INTERVAL,
    DEFAULT_CONNECTIONS,
    DEFAULT_IDLE_INTERVAL,
    DEFAULT_LEAD_TIME,
    MIN_IDLE_INTERVAL,
    CONF_DESTINATION_ID,
    CONF_DESTINATION_NAME,
    CONF_DESTINATION_TYPE,
    CONF_KIND,
    CONF_ORIGIN_ID,
    CONF_ORIGIN_NAME,
    CONF_ORIGIN_TYPE,
    KIND_COMMUTE,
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
CONF_LOCATION = "location"
LOCATION_SEARCH_LIMIT = 25
LOCATION_SEARCH_FETCH = 50  # over-fetch when filtering by type, then cap at the limit
TYPE_LABELS = {
    "stop": "Stop",
    "address": "Address",
    "street": "Street",
    "poi": "Place",
    "locality": "Town",
}


def _location_label(loc: Location) -> str:
    label = f"{loc.name} · {TYPE_LABELS.get(loc.type, loc.type)}"
    if loc.locality and loc.locality not in loc.name:
        label += f" · {loc.locality}"
    return label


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


class VrrLiveConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1
    MINOR_VERSION = 2

    def __init__(self) -> None:
        self._locations: dict[str, Location] = {}
        self._origin: Location | None = None
        self._destination: Location | None = None
        self._stops: dict[str, Stop] = {}
        self._stop: Stop | None = None
        self._directions: list[Direction] = []

    def _client(self) -> VrrClient:
        return VrrClient(async_get_clientsession(self.hass))

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(
            step_id="user", menu_options=["stop_search", "commute_origin"]
        )

    async def async_step_stop_search(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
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
            step_id="stop_search",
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
            # The same stop may be added several times (e.g. one entry per
            # direction), so no unique_id / abort here.
            return self.async_create_entry(
                title=title,
                data={CONF_STOP_ID: self._stop.id, CONF_STOP_NAME: self._stop.name},
                options={CONF_NUMBER: DEFAULT_NUMBER, CONF_DIRECTIONS: selected},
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

    # --- commute -----------------------------------------------------------

    async def _search_step(
        self,
        step_id: str,
        next_step: str,
        user_input: dict[str, Any] | None,
        types: tuple[str, ...] | None,
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                found = await self._client().search_locations(
                    user_input[CONF_QUERY],
                    LOCATION_SEARCH_FETCH if types is not None else LOCATION_SEARCH_LIMIT,
                )
            except VrrApiError:
                errors["base"] = "cannot_connect"
            else:
                if types is not None:
                    found = [l for l in found if l.type in types]
                if not found:
                    errors[CONF_QUERY] = "no_locations"
                else:
                    self._locations = {l.id: l for l in found[:LOCATION_SEARCH_LIMIT]}
                    return await getattr(self, f"async_step_{next_step}")()
        return self.async_show_form(
            step_id=step_id,
            data_schema=vol.Schema({vol.Required(CONF_QUERY): TextSelector()}),
            errors=errors,
        )

    def _pick_form(self, step_id: str, errors: dict[str, str] | None = None) -> ConfigFlowResult:
        options = [
            SelectOptionDict(value=l.id, label=_location_label(l))
            for l in self._locations.values()
        ]
        return self.async_show_form(
            step_id=step_id,
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_LOCATION, default=options[0]["value"]): SelectSelector(
                        SelectSelectorConfig(options=options, mode=SelectSelectorMode.LIST)
                    )
                }
            ),
            errors=errors or {},
        )

    async def async_step_commute_origin(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._search_step(
            "commute_origin", "commute_origin_pick", user_input, COMMUTE_ORIGIN_TYPES
        )

    async def async_step_commute_origin_pick(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            self._origin = self._locations[user_input[CONF_LOCATION]]
            return await self.async_step_commute_destination()
        return self._pick_form("commute_origin_pick")

    async def async_step_commute_destination(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._search_step(
            "commute_destination", "commute_destination_pick", user_input, None
        )

    async def async_step_commute_destination_pick(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        assert self._origin is not None
        if user_input is None:
            return self._pick_form("commute_destination_pick")
        destination = self._locations[user_input[CONF_LOCATION]]
        if destination.id == self._origin.id:
            return self._pick_form("commute_destination_pick", {"base": "same_location"})
        self._destination = destination
        await self.async_set_unique_id(f"commute:{self._origin.id}→{destination.id}")
        self._abort_if_unique_id_configured()
        return await self.async_step_commute_name()

    async def async_step_commute_name(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        assert self._origin is not None and self._destination is not None
        origin, destination = self._origin, self._destination
        if user_input is not None:
            title = (user_input.get(CONF_NAME) or "").strip() or (
                f"{_short_stop(origin.name)} → {_short_stop(destination.name)}"
            )
            return self.async_create_entry(
                title=title,
                data={
                    CONF_KIND: KIND_COMMUTE,
                    CONF_ORIGIN_ID: origin.id,
                    CONF_ORIGIN_NAME: origin.name,
                    CONF_ORIGIN_TYPE: origin.type,
                    CONF_DESTINATION_ID: destination.id,
                    CONF_DESTINATION_NAME: destination.name,
                    CONF_DESTINATION_TYPE: destination.type,
                },
                options={CONF_ACCESS_TIME: DEFAULT_ACCESS_TIME_STOP if origin.type == "stop" else 0},
            )
        return self.async_show_form(
            step_id="commute_name",
            data_schema=vol.Schema({vol.Optional(CONF_NAME): TextSelector()}),
            description_placeholders={
                "origin": origin.name,
                "destination": destination.name,
            },
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: ConfigEntry,
    ) -> VrrLiveOptionsFlow | CommuteOptionsFlow:
        if is_commute(config_entry):
            return CommuteOptionsFlow()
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


def _minutes(minimum: int, maximum: int) -> NumberSelector:
    return NumberSelector(
        NumberSelectorConfig(
            min=minimum, max=maximum, unit_of_measurement="min", mode=NumberSelectorMode.BOX
        )
    )


def _seconds(minimum: int, maximum: int) -> NumberSelector:
    return NumberSelector(
        NumberSelectorConfig(
            min=minimum, max=maximum, unit_of_measurement="s", mode=NumberSelectorMode.BOX
        )
    )


class CommuteOptionsFlow(OptionsFlowWithReload):
    """Options of a commute entry.

    Uses its own step id ("commute") so its labels do not clash with the stop
    options' "init" step in the translations.
    """

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self.async_step_commute(user_input)

    async def async_step_commute(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            # An empty weekday list counts as "not set".
            window = [
                bool(user_input.get(CONF_WINDOW_DAYS)),
                bool(user_input.get(CONF_WINDOW_START)),
                bool(user_input.get(CONF_WINDOW_END)),
            ]
            if any(window) and not all(window):
                errors["base"] = "incomplete_window"
            elif all(window) and str(user_input[CONF_WINDOW_START])[:5] == str(
                user_input[CONF_WINDOW_END]
            )[:5]:
                errors["base"] = "empty_window"
            idle = user_input.get(CONF_IDLE_INTERVAL) or 0
            if 0 < idle < MIN_IDLE_INTERVAL:
                errors[CONF_IDLE_INTERVAL] = "idle_too_short"
            if not errors:
                return self.async_create_entry(data=user_input)

        schema = vol.Schema(
            {
                vol.Required(CONF_ACCESS_TIME, default=0): _minutes(0, 60),
                vol.Required(CONF_CONNECTIONS, default=DEFAULT_CONNECTIONS): NumberSelector(
                    NumberSelectorConfig(min=1, max=6, mode=NumberSelectorMode.BOX)
                ),
                vol.Required(CONF_LEAD_TIME, default=DEFAULT_LEAD_TIME): _minutes(1, 30),
                vol.Required(
                    CONF_DELAY_THRESHOLD, default=DEFAULT_DELAY_THRESHOLD
                ): _minutes(1, 60),
                vol.Required(
                    CONF_SCAN_INTERVAL, default=DEFAULT_COMMUTE_SCAN_INTERVAL
                ): _seconds(MIN_SCAN_INTERVAL, 3600),
                vol.Optional(CONF_WINDOW_DAYS): SelectSelector(
                    SelectSelectorConfig(
                        options=[str(i) for i in range(7)],
                        multiple=True,
                        mode=SelectSelectorMode.DROPDOWN,
                        translation_key="weekdays",
                    )
                ),
                vol.Optional(CONF_WINDOW_START): TimeSelector(),
                vol.Optional(CONF_WINDOW_END): TimeSelector(),
                vol.Required(
                    CONF_IDLE_INTERVAL, default=DEFAULT_IDLE_INTERVAL
                ): _seconds(0, 86400),
            }
        )
        suggested = user_input if user_input is not None else dict(self.config_entry.options)
        return self.async_show_form(
            step_id="commute",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
        )
