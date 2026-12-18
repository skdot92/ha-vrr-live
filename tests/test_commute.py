"""Tests for commute settings and time windows."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.vrr_live.api import Journey, Leg
from custom_components.vrr_live.commute import (
    CommuteSettings,
    evaluate,
    in_window,
    next_window_start,
)

BERLIN = ZoneInfo("Europe/Berlin")
WD = frozenset({0, 1, 2, 3, 4})  # Mon-Fri


def at(s):
    return datetime.fromisoformat(s).replace(tzinfo=BERLIN)


def test_settings_defaults_stop_vs_address():
    assert CommuteSettings.from_options({}, "stop").access == 3
    s = CommuteSettings.from_options({}, "address")
    assert (s.access, s.connections, s.lead, s.threshold, s.scan_interval, s.idle_interval) == (0, 3, 2, 5, 120, 0)
    assert not s.has_window


def test_settings_parse_window_and_clamp():
    s = CommuteSettings.from_options({"window_days": ["0", "4"], "window_start": "06:30:00",
        "window_end": "09:00:00", "scan_interval": 30.0, "idle_interval": 100.0, "lead_time": 0.0}, "stop")
    assert s.days == frozenset({0, 4}) and s.start == time(6, 30) and s.end == time(9)
    assert s.has_window and (s.scan_interval, s.idle_interval, s.lead) == (60, 300, 1)
    assert not CommuteSettings.from_options({"window_days": [], "window_start": "06:30:00",
        "window_end": "09:00:00"}, "stop").has_window


@pytest.mark.parametrize("now, expected", [
    ("2026-12-07T06:30:00", True),   # Mon, start inclusive
    ("2026-12-07T08:59:59", True),
    ("2026-12-07T09:00:00", False),  # end exclusive
    ("2026-12-12T07:00:00", False),  # Saturday
])
def test_in_window(now, expected):
    assert in_window(at(now), WD, time(6, 30), time(9)) is expected


@pytest.mark.parametrize("now, expected", [
    ("2026-12-11T23:00:00", True),   # Fri 22-02
    ("2026-12-12T01:00:00", True),   # Sat early belongs to Fri window
    ("2026-12-12T23:00:00", False),  # Sat evening: no Sat window
    ("2026-12-11T02:30:00", False),
])
def test_in_window_overnight(now, expected):
    assert in_window(at(now), frozenset({4}), time(22), time(2)) is expected


def test_next_window_start():
    assert next_window_start(at("2026-12-07T05:00:00"), WD, time(6, 30)) == at("2026-12-07T06:30:00")
    assert next_window_start(at("2026-12-07T10:00:00"), WD, time(6, 30)) == at("2026-12-08T06:30:00")
    assert next_window_start(at("2026-12-11T10:00:00"), WD, time(6, 30)) == at("2026-12-14T06:30:00")


def test_next_window_start_dst():
    # 2026-03-29 is the spring-forward Sunday in Berlin.
    nxt = next_window_start(at("2026-03-28T12:00:00"), frozenset({6}), time(6, 30))
    assert nxt == datetime(2026, 3, 29, 6, 30, tzinfo=BERLIN) and nxt.utcoffset() == timedelta(hours=2)


# --- evaluate -----------------------------------------------------------

NOW = datetime(2026, 12, 1, 11, 40, tzinfo=UTC)
kw = dict(access=3, lead=2, threshold=5, count=3)


def utc(hm):
    return datetime.fromisoformat(f"2026-12-01T{hm}:00+00:00")


def _j(dep: str, *, cancelled=False, delay=0, legs=1, gap=10, dur=30) -> Journey:
    start = utc(dep)
    out = []
    for i in range(legs):
        dep_p = start
        arr_p = dep_p + timedelta(minutes=dur)
        out.append(
            Leg(
                mode="bus",
                line="542",
                direction="X",
                origin="ABCDEFG"[i],
                origin_platform=None,
                departure_planned=dep_p,
                departure_estimated=dep_p,
                destination="ABCDEFG"[i + 1],
                destination_platform=None,
                arrival_planned=arr_p,
                arrival_estimated=arr_p + timedelta(minutes=delay if i == 0 else 0),
                duration=dur,
                cancelled=cancelled,
            )
        )
        start = arr_p + timedelta(minutes=gap)
    return Journey(legs=out, interchanges=legs - 1)


def test_jumps_exactly_at_leave_at():
    js = [_j("11:50"), _j("12:20")]
    assert evaluate(js, utc("11:47"), **kw).leave_at == utc("11:47")
    assert evaluate(js, utc("11:47") + timedelta(seconds=1), **kw).leave_at == utc("12:17")


@pytest.mark.parametrize("now, on", [("11:44", False), ("11:45", True), ("11:47", True)])
def test_leave_now_window(now, on):  # leave_at 11:47, lead 2
    assert evaluate([_j("11:50")], utc(now), **kw).leave_now is on


def test_same_departure_keeps_earliest_arrival():
    st = evaluate([_j("12:00", dur=60), _j("12:00", dur=50), _j("12:30")], NOW, **kw)
    assert st.current.arrival == utc("12:50")
    assert [c["departure"] for c in st.connections] == [
        "2026-12-01T12:00:00+00:00",
        "2026-12-01T12:30:00+00:00",
    ]


def test_cancelled_is_skipped_and_reported():
    st = evaluate([_j("11:50", cancelled=True), _j("12:00")], NOW, **kw)
    assert st.leave_at == utc("11:57")
    assert st.problems == [{"type": "cancelled_skipped", "departure": "2026-12-01T11:50:00+00:00"}]
    assert [c["cancelled"] for c in st.connections] == [True, False]


def test_delay_threshold():
    assert evaluate([_j("12:00", delay=4)], NOW, **kw).problems == []
    assert evaluate([_j("12:00", delay=5)], NOW, **kw).problems == [{"type": "delay", "delay": 5}]


def test_tight_transfer_only_when_caused_by_delay():
    assert evaluate([_j("12:00", legs=2, gap=1)], NOW, **kw).problems == []  # planned tight
    st = evaluate([_j("12:00", legs=2, gap=10, delay=9)], NOW, **kw)  # 10 -> 1 min
    assert [p["type"] for p in st.problems] == ["delay", "tight_transfer"] and st.problems[1]["at"] == ["B"]


def test_no_connection_and_missing_departure():
    empty = Journey(
        legs=[replace(_j("12:00").legs[0], departure_planned=None, departure_estimated=None)],
        interchanges=0,
    )
    st = evaluate([empty, _j("11:41")], NOW, **kw)
    assert st.current is None and st.leave_at is None and not st.leave_now and st.connections == []


def test_count_limits_connections():
    assert len(evaluate([_j(f"12:{m:02d}") for m in range(0, 50, 10)], NOW, **kw).connections) == 3


def test_same_departure_prefers_running_over_cancelled():
    st = evaluate([_j("12:00", dur=50, cancelled=True), _j("12:00", dur=60)], NOW, **kw)
    assert st.current is not None and st.current.arrival == utc("13:00")
    assert st.problems == []
