"""Parser and client tests against recorded EFA responses (offline)."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re

import aiohttp
import pytest

from custom_components.vrr_live import api
from custom_components.vrr_live.api import (
    VERSION,
    StopNotFound,
    VrrApiError,
    VrrClient,
    directions_from,
    parse_stop_event,
)

from .conftest import load

ROOT = Path(__file__).parents[1]


async def test_departures_essen_hbf(efa) -> None:
    name, deps = await VrrClient(None).get_departures("de:05113:9289", 150)
    assert name == "Essen, Hauptbahnhof"
    assert len(deps) > 100
    assert all(d.planned.tzinfo is not None for d in deps)

    # Long-distance trains get "ICE 547", not a bare number.
    ice = [d for d in deps if d.product == "longdistance"]
    assert ice and all(re.match(r"^(ICE|IC|EC|FLX|NJ|ECE|RJ)\S* \d+", d.line) for d in ice), [
        d.line for d in ice
    ]
    # The same train delivered by two feeds is shown once.
    keys = [(d.line, d.planned) for d in deps if d.product in ("longdistance", "regional")]
    assert len(keys) == len(set(keys))

    # Platform changes are carried through.
    changed = [d for d in deps if d.platform_changed]
    assert changed and all(d.planned_platform for d in changed)

    # Disruption notes are never a bare "Störung." / "Bauarbeiten.".
    infos = [i for d in deps for i in d.infos]
    assert infos and all(len(i.split()) > 1 for i in infos)


async def test_directions_grundschoetteler(efa) -> None:
    _, deps = await VrrClient(None).get_departures("de:05914:2040", 40)
    dirs = directions_from(deps)
    assert [d.id for d in dirs] == ["de:05914:2040:0:1", "de:05914:2040:0:2"]
    side1, side2 = dirs
    assert "Hagen Kabel" in side1.destinations
    assert "Gevelsberg Hbf" in side2.destinations
    assert "→" in side2.label and "542" in side2.label
    # Every departure knows which side it leaves from.
    assert all(d.platform_id in {side1.id, side2.id} for d in deps)


async def test_unknown_stop_raises(efa) -> None:
    with pytest.raises(StopNotFound):
        await VrrClient(None).get_departures("de:99999:1")


async def test_search_stops(efa) -> None:
    stops = await VrrClient(None).search_stops("Grundschötteler Str")
    assert stops[0].id == "de:05914:2040"
    assert stops[0].products == ["bus"]


async def test_server_side_product_filter(efa) -> None:
    await VrrClient(None).get_departures("de:05113:9289", 20, {2, 3})
    params = efa.dm_calls()[0]
    assert params["includedMeans"] == "checkbox"
    assert params["inclMOT_2"] == params["inclMOT_3"] == "on"


@pytest.mark.parametrize(
    "event",
    [
        None,
        {},
        {"transportation": None},
        {"departureTimePlanned": "2026-12-01T10:00:00Z", "transportation": {"product": None}},
        {"departureTimePlanned": "2026-12-01T10:00:00Z", "transportation": {"destination": None}},
        {"departureTimePlanned": "2026-12-01T10:00:00Z", "departureTimeEstimated": "garbage"},
        {"departureTimePlanned": "2026-12-01T10:00:00Z", "infos": [None, {"infoLinks": None}]},
        {"departureTimePlanned": "2026-12-01T10:00:00", "location": None, "hints": [None]},
    ],
)
def test_malformed_events_do_not_raise(event) -> None:
    dep = parse_stop_event(event)
    if dep is not None:
        assert dep.planned.tzinfo is not None
        assert dep.minutes(datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)) == 60


async def test_bad_events_are_skipped_not_fatal(efa) -> None:
    good = load("dm_grundschoetteler")["response"]
    data = {**good, "stopEvents": [None, {"transportation": None}, *good["stopEvents"][:3]]}

    async def _get(self, endpoint, params):
        return data

    from unittest.mock import patch

    with patch("custom_components.vrr_live.api.VrrClient._get", _get):
        _, deps = await VrrClient(None).get_departures("de:05914:2040")
    assert len(deps) == 3


async def test_non_dict_response_is_an_api_error() -> None:
    class Resp:
        status = 200
        content_type = "application/json"

        def raise_for_status(self):
            pass

        async def json(self, content_type=None):
            return ["not", "a", "dict"]

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            pass

    class Session:
        def get(self, *a, **kw):
            return Resp()

    with pytest.raises(VrrApiError):
        await VrrClient(Session()).get_departures("x")


class _Resp:
    def __init__(self, status: int, body, content_type: str) -> None:
        self.status, self._body, self.content_type = status, body, content_type

    def raise_for_status(self):
        if self.status >= 400:
            raise aiohttp.ClientError(f"HTTP {self.status}")

    async def json(self, content_type=None):
        return self._body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        pass


class _Session:
    """Project endpoint answers like it does before the VRR switches it on."""

    def __init__(self, primary_live: bool = False) -> None:
        self.primary_live = primary_live
        self.urls: list[str] = []

    def get(self, url, **kw):
        self.urls.append(url)
        if url.startswith(api.BASE_URL) and not self.primary_live:
            return _Resp(400, None, "text/html")
        return _Resp(200, {"locations": []}, "application/json")


@pytest.fixture
def fresh_endpoint(monkeypatch):
    monkeypatch.setattr(api, "_primary_missing_at", None)


async def test_falls_back_until_project_endpoint_is_live(fresh_endpoint, monkeypatch) -> None:
    session = _Session()
    client = VrrClient(session)
    await client.search_stops("Essen")
    assert session.urls == [
        f"{api.BASE_URL}/XML_STOPFINDER_REQUEST",
        f"{api.FALLBACK_URL}/XML_STOPFINDER_REQUEST",
    ]
    # Later requests go straight to the fallback …
    await client.search_stops("Essen")
    assert session.urls[-1].startswith(api.FALLBACK_URL) and len(session.urls) == 3

    # … until the retry window is over and the project endpoint answers.
    session.primary_live = True
    monkeypatch.setattr(api, "PRIMARY_RETRY_SECONDS", 0)
    await client.search_stops("Essen")
    assert session.urls[-1].startswith(api.BASE_URL)
    assert api._primary_missing_at is None


async def test_project_endpoint_used_when_live(fresh_endpoint) -> None:
    session = _Session(primary_live=True)
    await VrrClient(session).search_stops("Essen")
    assert session.urls == [f"{api.BASE_URL}/XML_STOPFINDER_REQUEST"]


async def test_fallback_errors_are_api_errors(fresh_endpoint) -> None:
    class Down(_Session):
        def get(self, url, **kw):
            self.urls.append(url)
            return _Resp(400 if url.startswith(api.BASE_URL) else 503, None, "text/html")

    with pytest.raises(VrrApiError):
        await VrrClient(Down()).search_stops("Essen")


def test_versions_in_sync() -> None:
    manifest = json.loads((ROOT / "custom_components/vrr_live/manifest.json").read_text())
    card = (ROOT / "custom_components/vrr_live/frontend/vrr-live-card.js").read_text()
    assert manifest["version"] == VERSION
    assert f'const VERSION = "{VERSION}"' in card
