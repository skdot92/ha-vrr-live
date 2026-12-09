# Pendelstrecke (Commute) – Design

Stand: 2026-12-09 · Zielversion: 0.5.0

## Ziel

Ein neuer Eintragstyp **Pendelstrecke**: feste Strecke A → B (Haltestelle, Adresse
oder Ort), die regelmäßig über die Trip-API abgefragt wird. Die Entities beantworten
rollierend „Wann muss ich für die nächste erreichbare Verbindung los, wann bin ich da,
gibt es Probleme?“ und liefern einen Trigger „Jetzt los“ für Automationen.

## Entscheidungen

| Thema | Entscheidung |
|---|---|
| Use-Case | Rollierend „nächste Verbindung jetzt“ (keine Ankunfts-Zielzeit) |
| Start/Ziel | Beides frei gesucht über `search_locations` (Haltestelle, Adresse, Ort) |
| Verhalten bei verpasster Verbindung | Weiterspringen auf die nächste erreichbare; zusätzlich `leave_now` als Vorwarnung |
| Polling | Ein optionales Zeitfenster (Wochentage + Von/Bis) mit eigenem Intervall, außerhalb Leerlauf-Intervall oder gar nicht |
| Entities | Kern-Set: `leave_at`, `arrival`, `duration`, `leave_now`, `disruption` |
| Architektur | Ansatz A: Menü im Config-Flow, `entry.data["kind"] == "commute"`, eigener Coordinator pro Eintrag |

## Nicht im Umfang

Eigene Lovelace-Karte, mehrere Zeitfenster pro Commute, Ankunfts-Zielzeit-Modus,
Leave-now für Haltestellen-Einträge (eigenes Folge-Feature), Config-Subentries.

## 1. Config-Flow und Datenmodell

### Einstieg

`async_step_user` wird ein Menü (`async_show_menu`) mit den Optionen
`stop_search` („Haltestelle“) und `commute_origin` („Pendelstrecke“). Der bisherige
Suchschritt `user` heißt künftig `stop_search`; `stop` und `direction` bleiben
unverändert.

### Commute-Schritte

1. `commute_origin` – Textfeld `query` (min. 2 Zeichen) → `search_locations(query, 10)`.
   Leeres Ergebnis → Fehler `no_locations` am Feld; `VrrApiError` → `cannot_connect`.
   Danach Schritt `commute_origin_pick`: Auswahl (`SelectSelector`, Modus LIST) mit
   Label `"<name> · <Typ> · <locality>"` (Typ übersetzt, `locality` nur wenn vorhanden).
2. `commute_destination` / `commute_destination_pick` – identisch für das Ziel.
   Ziel gleich Start → Fehler `same_location`.
3. `commute_name` – optionales Textfeld `name`. Standard-Titel:
   `"<kurz(Start)> → <kurz(Ziel)>"` mit dem bestehenden `_short_stop`.

`unique_id = "commute:<origin_id>→<destination_id>"`; Duplikat →
`abort: already_configured`. Haltestellen-Einträge setzen weiterhin keine `unique_id`.

### `entry.data`

```python
{
    "kind": "commute",
    "origin_id": str, "origin_name": str, "origin_type": str,
    "destination_id": str, "destination_name": str, "destination_type": str,
}
```

Einträge ohne `kind` sind Haltestellen-Einträge. Keine Migration, kein Versionssprung.

### `entry.options` (Options-Flow mit Reload)

| Key | Standard | Bereich | Bedeutung |
|---|---|---|---|
| `access_time` | 0 bei `origin_type != "stop"`, sonst 3 | 0–60 min | Weg zum Start, wird von der Abfahrt abgezogen |
| `connections` | 3 | 1–6 | Anzahl im Attribut `connections` |
| `lead_time` | 2 | 0–30 min | Vorwarnzeit für `leave_now` |
| `delay_threshold` | 5 | 1–60 min | ab hier `disruption` an |
| `scan_interval` | 120 | 60–3600 s | Intervall (im Fenster bzw. ohne Fenster) |
| `window_days` | leer | Mo–So (Mehrfachauswahl) | leer = kein Fenster |
| `window_start` | – | `TimeSelector` | Fensterbeginn |
| `window_end` | – | `TimeSelector` | Fensterende |
| `idle_interval` | 0 | 0 oder 300–86400 s | Intervall außerhalb des Fensters; 0 = kein Polling |

Ein Fenster gilt nur, wenn `window_days`, `window_start` und `window_end` gesetzt sind.
Ist nur ein Teil gesetzt → Fehler `incomplete_window` im Options-Flow.
`access_time` wird beim Anlegen anhand von `origin_type` vorbelegt.

## 2. Coordinator, Polling, Auswertung

Neue Datei `custom_components/vrr_live/commute.py`.

### Reine Funktionen (ohne HA-Abhängigkeiten)

- `in_window(now_local, days, start, end) -> bool` – `days` als Wochentag-Indizes
  (0 = Montag). Bei `end <= start` läuft das Fenster über Mitternacht; maßgeblich ist
  der Wochentag des **Fensterbeginns**. `now_local` ist in der HA-Zeitzone
  (`dt_util.now()`). Ohne Fenster gilt der Commute als immer „im Fenster“.
- `next_window_start(now_local, days, start) -> datetime` – nächster Fensterbeginn
  strikt nach `now_local`.
- `evaluate(journeys, now, *, access, lead, threshold, count) -> CommuteState`:
  - Kandidaten = Journeys mit `departure − access ≥ now`, nach `departure` sortiert.
  - **Aktuell** = erster Kandidat ohne Ausfall (`cancelled` einer Fahrt-Leg).
  - `leave_at = aktuell.departure − access`.
  - `leave_now = 0 ≤ (leave_at − now) ≤ lead`.
  - `problems` (Liste, leer = keine):
    - `{"type": "cancelled_skipped", "departure": …}` je ausgefallenem Kandidaten vor der aktuellen,
    - `{"type": "delay", "delay": max_delay}` wenn `max_delay ≥ threshold`,
    - `{"type": "tight_transfer", "at": [...]}` wenn `tight_transfers` nicht leer.
  - `connections` = die ersten `count` Kandidaten (inkl. ausgefallener) als
    `Journey.as_dict()` plus `leave_at`.
  - Keine aktuelle Verbindung → `CommuteState` mit `current = None`.

`evaluate` läuft bei jedem 15-s-Tick neu; Weiterspringen kostet keine API-Anfrage.

### `CommuteCoordinator(DataUpdateCoordinator[CommuteData])`

- Einer pro Eintrag (`config_entry=entry`), kein Teilen.
- `CommuteData(journeys: list[Journey], fetched_at: datetime)`.
- Anfrage: `client.plan_trip(origin_id, destination_id, when=now + access,
  arrive_by=False, count=min(connections + 2, 8))`.
- `TripError` → `CommuteData([], now)` (kein Fehler, Debug-Log).
- `VrrApiError` → `UpdateFailed`, Backoff wie bei `StopCoordinator`
  (Verdopplung bis 4×, max. 15 min). Die letzten guten Daten bleiben
  `STALE_AFTER_SECONDS` (5 min) gültig.
- Intervall nach jedem Update (`_set_interval`):
  - kein Fenster → `scan_interval + jitter`,
  - im Fenster → `scan_interval + jitter`,
  - außerhalb, `idle_interval > 0` → `idle_interval`,
  - außerhalb, `idle_interval == 0` → Zeit bis `next_window_start`
    (die erste Abfrage im Fenster liegt damit genau am Fensterbeginn).
- Ist im Fenster (oder ohne Fenster) keine erreichbare Verbindung mehr übrig, ruft
  der Tick `async_request_refresh()` auf (vom Coordinator entprellt).
- Setup: immer ein erster Refresh, auch außerhalb des Fensters. Schlägt er mit
  `UpdateFailed` fehl → `ConfigEntryNotReady`.

### Gemeinsame Logik

Backoff/Jitter und die `fresh`-Logik (5-min-Toleranz) werden aus `StopCoordinator` in
einen kleinen Mixin `PollingHealth` in `coordinator.py` ausgelagert, den beide
Coordinators nutzen. Verhalten von `StopCoordinator` bleibt unverändert.

### `__init__.py`

`async_setup_entry` / `async_unload_entry` verzweigen über
`entry.data.get("kind") == "commute"` in `commute.async_setup_commute_entry` bzw.
`async_unload_commute_entry`. `runtime_data` ist dann `CommuteEntryData(coordinator,
options)`. `sensor.py` und `binary_sensor.py` verzweigen in `async_setup_entry` ebenso
und holen die Commute-Entities aus `commute_entities.py`.

## 3. Entities (`commute_entities.py`)

Der 15-s-Tick aus `VrrEntity` wird in einen Mixin `TickMixin` (in `entity.py`)
ausgelagert; `VrrEntity` und `CommuteEntity` nutzen ihn. `CommuteEntity` berechnet
`evaluate(...)` je Tick und schreibt den State nur bei geänderter Signatur.

Gerät: Name = Eintragstitel, Hersteller wie bisher, Modell `"<origin_name> →
<destination_name>"`, `entry_type = SERVICE`. `unique_id = "<entry_id>_<key>"`.
Verfügbar, solange der Coordinator `fresh` ist.

| Key | Plattform | State | Attribute |
|---|---|---|---|
| `leave_at` | sensor, `TIMESTAMP` | `leave_at` der aktuellen Verbindung, sonst `None` | `connections`, `summary` (Linien der Fahrt-Legs, mit „→“ verbunden), `access_time`, `in_window`, `origin`, `destination` |
| `arrival` | sensor, `TIMESTAMP` | Ankunft der aktuellen Verbindung | `planned`, `delay` |
| `duration` | sensor, `DURATION`, Einheit min | Dauer der aktuellen Verbindung | `interchanges` |
| `leave_now` | binary_sensor, Icon `mdi:walk` | `leave_now` | `leave_at`, `line` (erste Fahrt-Linie) |
| `disruption` | binary_sensor, `PROBLEM` | `bool(problems)` | `problems` |

Kein `state_class` (keine Langzeitstatistik). Attribution wie bei allen Entities.

Übersetzungen (`strings.json`, `translations/de.json`, `translations/en.json`):
Menü, alle neuen Flow-Schritte und Fehler (`no_locations`, `same_location`,
`incomplete_window`), Abbruchgrund `already_configured`, Options-Felder,
Entity-Namen, Location-Typen.

## 4. Tests und Doku

- `tests/test_commute.py` (rein):
  - `in_window`: normales Fenster, über Mitternacht, falscher Wochentag, Grenzen.
  - `next_window_start`: gleicher Tag, Folgetag, über das Wochenende.
  - `evaluate`: Sprung exakt bei `leave_at`, Ausfall übersprungen (+ Problem),
    `leave_now` an den Grenzen `0` und `lead`, Verspätung ≥/< Schwelle,
    knapper Umstieg, keine Verbindung.
- `tests/test_commute_integration.py`:
  - Coordinator mit gemocktem `plan_trip` aus `trip_grund_ruettenscheider.json`:
    Intervall im/außerhalb des Fensters (mit/ohne `idle_interval`), `TripError` →
    leer, `VrrApiError` → Backoff, Entities und States nach Setup.
  - Config-Flow: Menü, kompletter Commute-Pfad, `same_location`,
    `already_configured`, Options-Flow inkl. `incomplete_window`.
- Bestehende Flow-Tests werden auf den Menü-Einstieg umgestellt; alle bisherigen
  Tests bleiben grün.
- README: Abschnitt „Commute / Pendelstrecke“ mit Optionstabelle, Entity-Tabelle und
  Automationsbeispiel (`binary_sensor.<name>_leave_now` → `to: "on"` → Benachrichtigung).
- `manifest.json` und `api.VERSION` → 0.5.0.
