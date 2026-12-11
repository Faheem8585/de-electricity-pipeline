"""SMARD client tests with a fake HTTP session. No network."""

import datetime as dt

import pytest

from de_power.config import SERIES_BY_KEY
from de_power.smard_api import SmardApiError, chunks_for_window, fetch_series
from de_power.window import Window

WEEK = 7 * 24 * 3600 * 1000
H = 3600 * 1000


class FakeResponse:
    def __init__(self, payload, status=200):
        self._payload, self.status_code = payload, status

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def get(self, url, timeout=None):
        self.calls.append(url)
        if url not in self.routes:
            return FakeResponse({}, 404)
        return FakeResponse(self.routes[url])


def test_chunks_for_window_selects_overlapping_weeks():
    # 3-day window (73 hours). Files start 2 weeks before, 1 day before,
    # 2 days after the window start, and 3 weeks after.
    w = Window(dt.date(2026, 10, 24), dt.date(2026, 10, 26))
    day = 24 * H
    week_starts = [
        w.start_ms - 2 * WEEK,
        w.start_ms - day,
        w.start_ms + 2 * day,
        w.start_ms + 3 * WEEK,
    ]
    assert chunks_for_window(week_starts, w) == week_starts[1:3]


def test_fetch_series_filters_to_window_and_caches(tmp_path):
    series = SERIES_BY_KEY["solar"]
    w = Window(dt.date(2026, 10, 25), dt.date(2026, 10, 25))
    chunk = w.start_ms - 2 * H
    base = f"https://www.smard.de/app/chart_data/{series.filter_id}/{series.region}"
    points = [[chunk + i * 15 * 60 * 1000, float(i)] for i in range(4 * 30)]
    points[20][1] = None  # SMARD uses null for missing values
    session = FakeSession(
        {
            f"{base}/index_quarterhour.json": {"timestamps": [chunk]},
            f"{base}/{series.filter_id}_{series.region}_quarterhour_{chunk}.json": {
                "series": points
            },
        }
    )
    df = fetch_series(session, series, w, cache_dir=tmp_path, now_ms=chunk + 4 * WEEK)
    # 25-hour day = 100 quarter-hours; 8 points before the window are dropped
    assert len(df) == 100
    assert df["interval_start_ms"].min() == w.start_ms
    assert df["value"].isna().sum() == 1
    # The file is old enough to be cached; a second call does not fetch it again.
    assert len(list(tmp_path.glob("*.json"))) == 1
    fetch_series(session, series, w, cache_dir=tmp_path, now_ms=chunk + 4 * WEEK)
    assert sum("_quarterhour_" in c for c in session.calls) == 1


def test_recent_files_are_not_cached(tmp_path):
    series = SERIES_BY_KEY["solar"]
    w = Window(dt.date(2026, 10, 25), dt.date(2026, 10, 25))
    chunk = w.start_ms
    base = f"https://www.smard.de/app/chart_data/{series.filter_id}/{series.region}"
    session = FakeSession(
        {
            f"{base}/index_quarterhour.json": {"timestamps": [chunk]},
            f"{base}/{series.filter_id}_{series.region}_quarterhour_{chunk}.json": {
                "series": [[chunk, 1.0]]
            },
        }
    )
    fetch_series(session, series, w, cache_dir=tmp_path, now_ms=chunk + H)
    assert not list(tmp_path.glob("*.json"))


def test_no_overlapping_files_raises(tmp_path):
    series = SERIES_BY_KEY["solar"]
    w = Window(dt.date(2026, 10, 25), dt.date(2026, 10, 25))
    base = f"https://www.smard.de/app/chart_data/{series.filter_id}/{series.region}"
    session = FakeSession(
        {f"{base}/index_quarterhour.json": {"timestamps": [w.start_ms - 10 * WEEK]}}
    )
    with pytest.raises(SmardApiError):
        fetch_series(session, series, w, cache_dir=tmp_path)
