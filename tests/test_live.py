"""Smoke test against the real efa.vrr.de (run with: pytest -m live).

Only checks the schema, never timetable content, so it does not depend on
the time of day.
"""

from __future__ import annotations

import pytest

from custom_components.vrr_live.api import VrrClient, directions_from

pytestmark = pytest.mark.live


async def test_live_schema(real_session) -> None:
    client = VrrClient(real_session)
    stops = await client.search_stops("Essen Hbf")
    assert stops and stops[0].id.startswith("de:")
    name, deps = await client.get_departures(stops[0].id, 30)
    assert name
    for d in deps:
        assert d.line and d.planned.tzinfo is not None and d.product
    assert directions_from(deps) or not deps
