# VRR Live for Home Assistant

Real-time departures for any bus, tram, U-Bahn, S-Bahn or train stop in the
**Verkehrsverbund Rhein-Ruhr (VRR)** – Essen, Düsseldorf, Dortmund, Duisburg,
Bochum, Wuppertal, Hagen, Gelsenkirchen and the rest of the Rhein-Ruhr area.
Includes a departure-board card in the spirit of the MVG Live card.

> 🇩🇪 **Kurz auf Deutsch:** Echtzeit-Abfahrten für alle VRR-Haltestellen in Home Assistant.
> Haltestelle suchen, **Richtung wählen** (jede Haltestellenseite einzeln), fertig.
> Du bekommst einen Abfahrts-Sensor, einen Sensor „Nächste Abfahrt“ für Automationen,
> einen Störungs-Sensor und eine Abfahrtstafel-Karte, die automatisch geladen wird.
> Neu: eine **Pendelstrecke** (Start → Ziel) liefert dir, wann du losgehen musst – als Sensor
> und als „Jetzt losgehen“-Schalter für Automationen, optional nur in einem Zeitfenster.

<a href="https://www.vrr.de/"><img src="docs/vrr-logo.svg" alt="VRR" height="40" align="right"></a>

Data source: **[Verkehrsverbund Rhein-Ruhr (VRR)](https://www.vrr.de/)**, via
the EFA interface behind [haltestellenmonitor.vrr.de](https://haltestellenmonitor.vrr.de/).
No API key needed. The VRR logo and the link to vrr.de are shown as source
attribution at the VRR's request. This is a community project, not a VRR product.

## Features

- **UI setup with direction:** search a stop, then pick the direction(s) you
  want. Each side of a stop is offered with where its departures go, e.g.
  `2 · → Gevelsberg Hbf, Hagen Westerbauer Schleife (542)`.
- **Three entities per entry:**
  | Entity | State | Use |
  | --- | --- | --- |
  | `sensor.<name>_departures` | minutes to the next departure that runs | card, dashboards; attribute `departures` |
  | `sensor.<name>_next_departure` | timestamp of the next departure that runs | automations ("leave now") |
  | `binary_sensor.<name>_disruption` | on if one of the next departures is cancelled or late ≥ threshold | notifications |
- **Filters:** direction, lines (picked from the lines actually served),
  transport type (sent to the API, so busy stations still return enough),
  destination contains / excludes, walking time, hide cancelled.
- **Details:** platform changes ("Pl. 11 instead of 10"), delay reasons,
  readable disruption notes, ICE/IC train numbers.
- **Light on the public API:** all entries for the same stop share one request,
  requests are sized to your filters, minimum interval 60 s with jitter and
  back-off on errors. Short outages keep showing the last data for 5 minutes.
- **Commute:** pick a start and a destination and get the time to leave for
  the next connection, arrival, duration and a "leave now" flag, optionally
  only inside a daily time window (see [Commute](#commute)).
- **Leave card** `custom:vrr-leave-card`: "Leave in 4 min" for the next
  departure you can still catch, with urgency colours.
- **Trip planner card** `custom:vrr-trip-card`: fixed start stop, destination
  with suggestions, favourites, transfers, platforms, walking, delays.
- **Card** `custom:vrr-live-card` ships with the integration and is loaded
  automatically. It shows the direction on every row and groups by stop side
  when a stop has 2–4 sides. Both cards show the VRR logo and a link to
  vrr.de as the data source.

## Installation

Requires Home Assistant 2025.8 or newer.

### HACS

1. HACS → ⋮ → *Custom repositories* → add `https://github.com/skdot92/ha-vrr-live`, type *Integration*.
2. Install **VRR Live**, restart Home Assistant.

### Manual

Copy `custom_components/vrr_live` into your `config/custom_components/` folder and restart.

## Setup

*Settings → Devices & services → Add integration → VRR Live*:

1. Search for your stop (e.g. `Essen Hbf`, `Grundschötteler Str`).
2. Pick it from the list (transport types are shown next to each stop).
3. Pick one or more directions – or none for all. Optionally give it a name.

Add the same stop again for the other direction or a different filter; both
entries share one API request.

Under **Configure** you can change:

| Option | Meaning |
| --- | --- |
| Number of departures | How many departures the sensor keeps (1–30) |
| Direction(s) | Stop sides to include (empty = all) |
| Lines | Pick from the lines currently served, or type one (empty = all) |
| Transport types | ICE/IC, RE/RB, S-Bahn, U-Bahn/Stadtbahn, Tram, Schwebebahn, Bus, TaxiBus/AST, SEV … |
| Destination contains / excludes | Comma-separated text, e.g. `Messe` / `Schleife` |
| Walking time | Hide departures leaving sooner than *n* minutes |
| Hide cancelled | Otherwise shown struck through (the state always skips them) |
| Delay threshold | When the disruption sensor turns on (default 5 min) |
| Update interval | Seconds between requests (≥ 60, default 60) |

## Card

```yaml
type: custom:vrr-live-card
entity: sensor.hagen_grundschotteler_str_departures
# optional
title: Bus to town
max_entries: 8
group_by_direction: auto   # auto | always | never
show_platform: true
show_clock_time: false     # "10:42" instead of "5 min"
show_infos: true           # platform change, delay reason or disruption note
hide_header: false
```

The card also has a visual editor and appears in the card picker as *VRR Live*.

## Leave card

Big "Leave in 4 min" for the next departure you can still catch, coloured by
urgency (green → amber → red "Leave now!"), with the line, departure time,
delay, platform and the next options. Cancelled departures you would have
taken are mentioned. Good for a hallway tablet.

```yaml
type: custom:vrr-leave-card
entity: sensor.hagen_grundschotteler_str_departures
# optional
title: Bus to work
walk_time: 6      # minutes to the stop; default = the entry's walking time
warn_at: 3        # amber from this many minutes before you have to leave
show_next: 2      # further options below (0 = none)
hide_header: false
```

Tip: set the walking time in the entry's options, so the sensor and the
"leave now" automation use the same value.

## Trip planner card

Plan a trip from your stop: type an address, stop or place (with suggestions),
or tap a favourite. Shows connections with transfers, platforms, walking and
real-time delays; tap a connection for the details, *Later* for more.

```yaml
type: custom:vrr-trip-card
entity: sensor.hagen_grundschotteler_str_departures   # start = this stop
results: 4
favorites:
  - name: Arbeit
    destination: Essen Rüttenscheider Straße 1
    icon: mdi:briefcase
  - name: Essen Hbf
    destination: de:05113:9289                          # stop/location id also works
    icon: mdi:train
```

The card uses two actions you can also call from scripts and automations:

```yaml
action: vrr_live.plan_trip
data:
  origin: sensor.hagen_grundschotteler_str_departures   # or a stop id / name
  destination: Essen Rüttenscheider Straße 1
  time: "2026-12-02 07:45:00"     # optional, default now
  arrive_by: true                  # optional
  results: 3
response_variable: trip
```

`vrr_live.search_location` (`query`) returns matching stops, addresses and places.

## Commute

A commute entry watches one route (start → destination) instead of a stop and
tells you when to leave. Add it via *Add integration → VRR Live → Commute*:

1. Search the **start** and pick it. Only a stop, an address or a place of
   interest is possible (streets and towns have no meaningful leave time).
2. Search the **destination** and pick it (any type).
3. Optionally give the entry a **name**. The default is `<start> → <destination>`.

The same start/destination pair can only be added once. Everything else is set
under *Configure*:

| Option | Default | Range | Meaning |
| --- | --- | --- | --- |
| Access time | preset to 3 min for a stop at creation, 0 otherwise | 0–60 min | walk to the start, subtracted from the departure |
| Connections | 3 | 1–6 | number of connections in the `connections` attribute |
| Lead time | 2 min | 1–30 min | how early `leave_now` turns on |
| Delay threshold | 5 min | 1–60 min | from this delay on `disruption` turns on |
| Update interval | 120 s | 60–3600 s | polling inside the window (at least 600 s without a window) |
| Window days | empty | Mon–Sun | empty = no window |
| Window start / end | – | time | daily window, may cross midnight; start and end must differ |
| Idle interval | 0 | 0 or 300–86400 s | polling outside the window, 0 = no polling until the next window starts |

A window only applies if days, start and end are all set, otherwise the form
reports an error. **Setting a time window is recommended:** trip responses are
large (about 1 MB), so without a window the integration normally polls only every
10 minutes, whatever interval you choose. It fetches earlier only once every known
connection has been missed (at most once a minute).

| Entity (entry "Work") | State | Attributes |
| --- | --- | --- |
| `sensor.work_leave_at` | time to leave for the current connection | `connections`, `summary`, `access_time`, `in_window`, `origin`, `destination` |
| `sensor.work_arrival` | arrival of the current connection | `planned`, `delay` |
| `sensor.work_duration` | duration in minutes | `interchanges` |
| `binary_sensor.work_leave_now` | on during the lead time before the leave time, only inside the time window (if one is set); turns off once the leave time has passed | `leave_at`, `line` |
| `binary_sensor.work_disruption` | on if a cancelled connection had to be skipped, the current connection is delayed by at least the delay threshold, or a delay makes a transfer tight (< 2 min); planned-tight transfers do not count | `problems` (types `cancelled_skipped`, `delay`, `tight_transfer`) |

```yaml
triggers:
  - trigger: state
    entity_id: binary_sensor.work_leave_now
    to: "on"
actions:
  - action: notify.mobile_app_phone
    data:
      message: >
        Leave now: {{ state_attr('binary_sensor.work_leave_now', 'line') }}
```

## Automations

Notify when the next bus in your direction is cancelled or late:

```yaml
triggers:
  - trigger: state
    entity_id: binary_sensor.hagen_grundschotteler_str_disruption
    to: "on"
actions:
  - action: notify.mobile_app_phone
    data:
      message: >
        {% set p = state_attr('binary_sensor.hagen_grundschotteler_str_disruption', 'problems')[0] %}
        {{ p.line }} → {{ p.destination }}: {{ 'fällt aus' if p.cancelled else '+' ~ p.delay ~ ' min' }}
```

"Leave now" 8 minutes before the next departure:

```yaml
triggers:
  - trigger: template
    value_template: >
      {{ states('sensor.hagen_grundschotteler_str_next_departure') | as_datetime
         - timedelta(minutes=8) <= now() }}
```

Each item in the `departures` attribute has: `line`, `destination`, `direction`,
`product`, `platform`, `platform_id`, `planned_platform`, `platform_changed`,
`planned`, `estimated`, `time`, `minutes`, `delay`, `delay_reason`,
`cancelled`, `realtime`, `infos`.

## How is this different from …?

[OpenPublicTransport](https://github.com/NerdySoftPaw/openpublictransport) and
[ha-db_infoscreen](https://github.com/FaserF/ha-db_infoscreen) cover VRR as one
of many networks. VRR Live does one network in depth: per-direction setup from
real data, shared requests per stop, VRR specifics (TaxiBus vs. Schwebebahn,
SEV, platform changes) and a card that ships with it.

## Development

```bash
python3.13 -m venv .venv && .venv/bin/pip install pytest-homeassistant-custom-component pytest-cov home-assistant-frontend
.venv/bin/pytest            # offline tests on recorded API responses
.venv/bin/pytest -m live    # smoke tests against the live VRR endpoint
```

## License

MIT
