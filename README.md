# VRR Live for Home Assistant

Real-time departures for any bus, tram, U-Bahn, S-Bahn or train stop in the
**Verkehrsverbund Rhein-Ruhr (VRR)** – Essen, Düsseldorf, Dortmund, Duisburg,
Bochum, Wuppertal, Gelsenkirchen and the rest of the Rhein-Ruhr area.
Includes a departure-board card in the spirit of the MVG Live card.

> 🇩🇪 Echtzeit-Abfahrten für alle VRR-Haltestellen als Home-Assistant-Sensor –
> inklusive Abfahrtstafel-Karte für das Dashboard.

Data comes from the public EFA interface behind
[haltestellenmonitor.vrr.de](https://haltestellenmonitor.vrr.de/) (`efa.vrr.de`).
No API key needed.

## Features

- Set up through the UI: type a stop name, pick it from the list.
- One sensor per stop: state = minutes until the next departure,
  attribute `departures` = the upcoming departures (line, destination,
  platform, planned/realtime time, delay, cancellation, disruption notes).
- Filters per stop: transport type, lines, destination, platform,
  walking time (hide what you can't catch anyway), hide cancelled trips.
- Add the same stop several times with different filters
  (e.g. "U11 towards Messe" and "all trains").
- Lovelace card `custom:vrr-live-card` is shipped with the integration and
  loaded automatically – no separate resource to install.

## Installation

### HACS

1. HACS → ⋮ → *Custom repositories* → add `https://github.com/skdot92/ha-vrr-live`, type *Integration*.
2. Install **VRR Live**, restart Home Assistant.

### Manual

Copy `custom_components/vrr_live` into your `config/custom_components/` folder and restart.

## Setup

*Settings → Devices & services → Add integration → VRR Live*, search for your stop
(e.g. `Essen Hbf`, `Düsseldorf Heinrich-Heine-Allee`) and select it.
Filters live under the entry's **Configure** button.

| Option | Meaning |
| --- | --- |
| Number of departures | How many departures the sensor keeps (1–30) |
| Transport types | ICE/IC, RE/RB, S-Bahn, U-Bahn/Stadtbahn, Tram, Schwebebahn, Bus, AST/Rufbus, SEV … (empty = all) |
| Lines | Comma-separated, e.g. `U11, 107, SB16` |
| Destinations | Destination contains one of these, e.g. `Messe, Bredeney` |
| Platforms | e.g. `1, 2` or `Gleis 4` |
| Walking time | Hide departures leaving sooner than *n* minutes |
| Hide cancelled | Drop cancelled trips instead of showing them struck through |
| Update interval | Seconds between API polls (≥ 30, default 60) |

## Card

```yaml
type: custom:vrr-live-card
entity: sensor.essen_hauptbahnhof_departures
# optional
title: Essen Hbf
max_entries: 8
show_platform: true      # default true
show_clock_time: false   # "10:42" instead of "5 min"
show_infos: true         # first disruption note under the destination
hide_header: false
```

The card also has a visual editor and appears in the card picker as *VRR Live*.

## Using the data in templates

```jinja
{% set d = state_attr('sensor.essen_hauptbahnhof_departures', 'departures')[0] %}
{{ d.line }} → {{ d.destination }} in {{ d.minutes }} min{% if d.delay %} (+{{ d.delay }}){% endif %}
```

Each departure has: `line`, `destination`, `product`, `product_name`, `platform`,
`planned`, `estimated`, `time`, `minutes`, `delay`, `cancelled`, `realtime`, `infos`.

## Notes

- This is an unofficial project and not affiliated with the VRR.
  Please keep the update interval reasonable.
- The EFA backend also covers stops outside VRR (it is a nationwide DELFI
  instance), so stops in the rest of NRW usually work too.

## License

MIT
