# CLAUDE.md – VRR Live (Home-Assistant-Integration)

Echtzeit-Abfahrten und Fahrtauskunft für den Verkehrsverbund Rhein-Ruhr (VRR) in
Home Assistant, als Custom Integration `vrr_live` mit zwei mitgelieferten Lovelace-Karten.
Repo: https://github.com/skdot92/ha-vrr-live · Lizenz MIT · aktuell v0.4.0.

## Arbeitsweise

- **Sprache:** mit dem Maintainer Deutsch, „du“. Code, Kommentare, Commits, PRs, README auf Englisch
  (README hat einen kurzen deutschen Absatz). Release Notes zweisprachig (Deutsch zuerst).
- **Nur auf ausdrücklichen Wunsch:** committen, pushen, mergen, Releases anlegen, Branches löschen,
  PRs an fremde Repos (z. B. hacs/default). Jede dieser Aktionen einzeln bestätigen lassen;
  ein „Ja“ zu Schritt A gilt nicht für Schritt B.
- **Nachrichten an Dritte** (VRR, Foren, HACS-Maintainer) nur als Entwurf liefern, nie selbst senden.
  Ton: natürlich, kurz, nicht „KI-mäßig“, wenig Aufzählungen.
- **Ablauf für Änderungen:** Branch → Umsetzung → Tests (offline + live) → bei größeren Themen
  Sichttest der Karten in der lokalen HA-Instanz → PR → vor dem Merge bei Bedarf `/council`-Review
  → Merge (Squash, Branch löschen) → Release als eigener Schritt.
- **Ein Thema pro PR.** Version-Bump gehört zum PR, der das Release auslöst.
- **Council-Reviews lohnen sich:** Das Review zu v0.2 fand Filter-Aushungern an Knotenpunkten,
  Parser-Abstürze und doppeltes Polling; das Review zu PR #5 kippte den Endpunkt-Rückfall
  (siehe „Entscheidungen“). Lieber vereinfachen als komplexe Übergangslogik härten.
- Auto-fix (CI-Überwachung durch die Desktop-App) kann pro PR eingeschaltet werden; dann nicht
  selbst CI pollen.

## Struktur

```
custom_components/vrr_live/
  api.py            HA-freier EFA-Client (VrrClient), Dataclasses, Parser, VERSION, BASE_URL, ATTRIBUTION
  coordinator.py    StopCoordinator (ein Request pro Haltestelle, geteilt), Profile (Filter je Eintrag)
  __init__.py       Setup/Unload, Migration (minor_version 2), Services, Karten-Static-Path
  entity.py         VrrEntity-Basis: 15-s-Tick, Fingerprint-basiertes Schreiben, available = fresh
  sensor.py         Abfahrten (Minuten, keine device_class → kein Verlaufsdiagramm), Nächste Abfahrt (TIMESTAMP)
  binary_sensor.py  Störung (PROBLEM): Ausfall oder Verspätung ≥ Schwelle
  config_flow.py    Suche → Haltestelle → Richtung(en); OptionsFlowWithReload; Kurz-Titel
  services.py       vrr_live.search_location, vrr_live.plan_trip (SupportsResponse.ONLY)
  frontend/vrr-live-card.js   vrr-live-card (Abfahrtstafel) + vrr-trip-card (Fahrt planen), Vanilla JS
  brand/            eigenes Icon (lila Abfahrtstafel) – NICHT das VRR-Logo
docs/vrr-logo.svg   offizielles VRR-Logo (vom VRR geschickt) für README
tests/              pytest + pytest-homeassistant-custom-component, Fixtures = aufgezeichnete EFA-Antworten
```

`VERSION` steht an drei Stellen (api.py, manifest.json, `const VERSION` in der Karte);
`test_versions_in_sync` prüft das.

## VRR-Datenzugang (Stand Dezember 2026)

- Aktuell: `BASE_URL = "https://efa.vrr.de/standard"` (EFA rapidJSON hinter haltestellenmonitor.vrr.de).
- Der VRR hat auf Anfrage einen **eigenen Projekt-Pfad** eingerichtet (ohne API-Key). Er ist noch nicht
  freigeschaltet (DM/STOPFINDER → 400 text/html, TRIP → 200 text/html Weiterleitungsseite).
  **Sobald er JSON liefert:** `BASE_URL` in api.py umstellen (TODO-Kommentar), alle drei Anfragetypen
  live prüfen, Release v0.4.1. Den Projekt-Pfad **nicht** im README nennen (schlüsselloser Zugang).
- **Auflage des VRR:** https://www.vrr.de/ als Quelle nennen und das gelieferte Logo nutzen. Umgesetzt als
  Footer „Quelle vrr.de“ mit Logo in beiden Karten (nicht abschaltbar – Feature-Requests dazu ablehnen),
  `attribution` an allen Entitäten und in beiden Service-Antworten, README-Absatz
  („at the VRR's request … not a VRR product“). Tests prüfen das.
- Offizieller Weg für Entwickler wäre der VRR OpenService (Kontakt openvrr@vrr.de); Testserver
  `openservice-test.vrr.de` ist nicht für Produktion.
- User-Agent: `ha-vrr-live/<VERSION> (+https://github.com/skdot92/ha-vrr-live)`, Timeout 15 s.

## EFA-API – Erkenntnisse

- Endpunkte: `XML_STOPFINDER_REQUEST`, `XML_DM_REQUEST` (Abfahrten; `useAllStops=1`, `useRealtime=1`,
  `limit`), `XML_TRIP_REQUEST2` (Fahrten). Immer `outputFormat=rapidJSON`.
- **Serverseitiger Verkehrsmittelfilter:** `includedMeans=checkbox` + `inclMOT_<klasse>=on`. Wichtig an großen
  Knoten (Essen Hbf), sonst verdrängen Züge die gesuchten Busse aus dem `limit`.
- **Haltestellenseiten = Richtungen:** jede Seite hat eine stabile Platform-ID, z. B. `de:05914:2040:0:1`
  und `:0:2` (Hagen Grundschötteler Str.). Daraus baut `directions_from()` die Richtungsauswahl mit Zielen.
- Produktklassen: Klasse 11 ist **sowohl Schwebebahn als auch TaxiBus** → per Name unterscheiden.
  Fußwege 97–100. ICE/IC-Namen aus `trainType` + `trainNumber`. Doppelte Züge aus zwei Feeds per
  (Linie, Planzeit) deduplizieren.
- Gleiswechsel: `properties.platformChange == "changed"` + `plannedPlatformName`.
  Verspätungsgrund: `hints` mit Typ `RTIncidentCall`. Generische Info-Titel („Störung.“) überspringen,
  stattdessen Inhalt (≤ 160 Zeichen).
- Zeiten ohne Zone sind UTC-naiv → als UTC parsen. Trip-Zeitparameter (`itdDate`/`itdTime`/
  `itdTripDateTimeDepArr`) in Europe/Berlin.
- Unbekannte Haltestelle: HTTP 200 mit leeren `locations` → `StopNotFound`.
- Freitext-Ziele im Trip-Request scheitern mit „multiple matches“ → **immer erst per Stopfinder auflösen**.
- Trip-Antworten sind ~1 MB (`properties.frequency`, nicht abschaltbar); Fixture deshalb gekürzt.
- Unbekannter Request-Typ liefert ebenfalls 400 text/html – 400 heißt also nicht zwingend „Pfad fehlt“.
- Kaputte Einzel-Events überspringen statt den ganzen Abruf scheitern zu lassen.

## Home-Assistant-Muster

- Mindestversion HA **2025.8** (hacs.json, README); `OptionsFlowWithReload` und
  `AddConfigEntryEntitiesCallback` existieren dort. Brand-Ordner im Integrationsordner ab HA 2026.3.
- Ein `StopCoordinator` pro Haltestelle in `hass.data[DOMAIN]`, mehrere Einträge (z. B. beide Richtungen)
  teilen sich einen Request; `limit` und MOT-Filter richten sich nach der Vereinigung aller Profile.
  Mindestintervall 60 s + 0–15 s Jitter, exponentielles Backoff bis 15 min, alte Daten 5 min weiter zeigen.
- Optionen mit `add_suggested_values_to_schema`, damit geleerte Felder wirklich entfernt werden
  (das Frontend lässt geleerte optionale Felder weg).
- Unique IDs `"{entry_id}_{key}"`; Migration von v0.1 (`"{stop_id}_{entry_id}"`) in `async_migrate_entry`.
- Entitäten einer aktiven Config Entry lassen sich nicht löschen – nur deaktivieren oder Eintrag entfernen.
- Titel/Namen kurz: `_short_stop()` lässt den Ort weg, außer bei generischen Namen (Hbf, Rathaus …).
- Zustand der Sensoren überspringt ausgefallene Fahrten; `_unrecorded_attributes` für große Listen.
- Karten werden über Static Path + `add_extra_js_url(...?v=VERSION)` automatisch geladen.

## Karten (frontend/vrr-live-card.js)

- Abfahrtstafel: Richtung in jeder Zeile, `group_by_direction` auto/always/never (auto bei 2–4 Seiten),
  Gleiswechsel „Gl. 11 statt 10“, Verspätungsgrund, Stale-Hinweis nach 3 min.
  Rendert nur neu, wenn sich der HTML-String ändert (kein Flackern).
- Fahrt planen: statisches Gerüst einmal bauen, Vorschläge mit 350 ms Debounce, Favoriten-Buttons,
  Service-Aufruf über `hass.callWS({type: "call_service", …, return_response: true})`.
- Alles Nutzer-/API-Text geht durch `esc()`.
- Nach JS-Änderungen: `node --check custom_components/vrr_live/frontend/vrr-live-card.js`.

## Tests

```bash
.venv/bin/pytest            # offline, aufgezeichnete Antworten (FakeEfa patcht VrrClient._get)
.venv/bin/pytest -m live    # Live-Smoke-Tests gegen den echten VRR-Endpunkt
.venv/bin/pytest --cov=custom_components.vrr_live   # Abdeckung ~95 %
```

- `FakeEfa` (conftest.py) routet DM/SF/TRIP auf Fixtures und emuliert `inclMOT` und `limit`.
  Fixture-Lookup mit `.lower()`, **nicht** `casefold()` (macht aus „ß“ „ss“).
- Zeit wird mit freezer auf den Fixture-Zeitpunkt eingefroren (`at_fixture_time`).
- Live-Marker öffnet Sockets wieder (trylast-Hook in conftest.py); Tests brauchen zusätzlich
  `home-assistant-frontend` (sonst fehlt `hass_frontend`).
- CI: `.github/workflows/validate.yml` (hassfest + HACS-Action), `tests.yml` (offline bei Push/PR,
  live nur per Zeitplan/manuell).

## Lokale Entwicklungsinstanz

- `.venv` (Python 3.13, HA 2026.2.x), `.ha-config/` mit Symlink
  `custom_components/vrr_live -> ../../custom_components/vrr_live` (beides gitignored).
- Start: `.venv/bin/hass -c .ha-config --skip-pip` → http://localhost:8123.
  `--skip-pip` ist nötig, weil HAs Laufzeit-pip am Leerzeichen in „Private Projekte“ scheitert;
  fehlende Abhängigkeiten von Kern-Komponenten (z. B. hassil, mutagen, PyMetno, radios, gTTS, pycountry)
  von Hand in die venv installieren. Fehler `subscribeServices unknown_error` im Browser = solche fehlende Pakete.
- Code-Änderungen brauchen einen Neustart der Instanz; „Another instance is already running“ heißt,
  sie läuft schon (im Hintergrund).
- Karten ohne Login prüfen: auf der Seite `/vrr_live/vrr-live-card.js?x=<zeit>` importieren und die
  Elemente mit einem Mock-`hass` rendern (Cache-Busting-Parameter nötig).

## Releases und HACS

- Release-Ablauf: Version an drei Stellen anheben → PR → Merge → `gh release create vX.Y.Z --target <volle SHA>`.
  (`gh pr merge --match-head-commit` und `--target` brauchen die **volle** SHA.)
- HACS-Default-Antrag: https://github.com/hacs/default/pull/15366 (offen seit 01.12.2026). Fehlender Check
  „Require Pull Request labels“ ist normal, bis ein Maintainer „New default repository“ setzt.
  Laut Vorlage **kein Review anfordern, nicht nachfragen**. Bis dahin Installation als Custom Repository.
- Repo-Voraussetzungen erfüllt: öffentlich, Issues an, Beschreibung, Topics, Releases, grüne Validierung.

## Entscheidungen (mit Begründung)

- **Kein automatischer Rückfall zwischen Endpunkten** (PR #5, Council-Review): Der Rückfall griff beim
  Trip-Pfad nicht (200 HTML), hätte beim Umschalten (5xx/Timeout) nicht gegriffen, koppelte alle
  Anfragetypen über ein globales Flag und hätte bei 403 wie eine Umgehung einer VRR-Sperre gewirkt.
  Stattdessen: Umstellung per Release, sobald der Projekt-Pfad live ist.
- **Kein Verlaufsdiagramm** für den Abfahrten-Sensor (keine Einheit/device_class) – vom Maintainer nicht gewünscht.
- **Eigenes Integrations-Icon** statt VRR-Logo; das VRR-Logo nur als Quellenangabe.
- Fahrtplaner als eigene Karte mit festem Start (Sensor oder Haltestellen-ID), Ziel als Freitext oder Favorit.
