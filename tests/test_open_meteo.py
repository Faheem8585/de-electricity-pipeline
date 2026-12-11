"""Open-Meteo client tests with a fake session. No network."""

import datetime as dt
import json

import pytest

from de_power.config import WEATHER_LOCATIONS
from de_power.open_meteo import (
    ARCHIVE_URL,
    FORECAST_URL,
    OpenMeteoError,
    fetch_weather,
    parse_response,
    utc_date_range,
)
from de_power.window import Window

TWO = WEATHER_LOCATIONS[:2]


def test_parse_response_fixture(fixtures_dir):
    payloads = json.loads((fixtures_dir / "fixture_open_meteo_two_locations.json").read_text())
    df = parse_response(payloads, TWO, "archive")
    assert len(df) == 4
    assert df["location_key"].tolist() == ["husum", "husum", "kassel", "kassel"]
    assert df["wind_speed_100m"].isna().sum() == 1  # null stays null
    assert (df["endpoint"] == "archive").all()


def test_non_utc_response_is_rejected(fixtures_dir):
    payloads = json.loads((fixtures_dir / "fixture_open_meteo_two_locations.json").read_text())
    payloads[0]["utc_offset_seconds"] = 3600
    with pytest.raises(OpenMeteoError):
        parse_response(payloads, TWO, "archive")


def test_utc_date_range_covers_local_window():
    # Local 1 Jan starts 31 Dec 23:00 UTC; local 10 Dec ends 10 Dec 23:00 UTC.
    w = Window(dt.date(2026, 1, 1), dt.date(2026, 12, 10))
    assert utc_date_range(w) == (dt.date(2025, 12, 31), dt.date(2026, 12, 10))


class Resp:
    def __init__(self, status, payload):
        self.status_code, self._payload, self.text = status, payload, json.dumps(payload)

    def json(self):
        return self._payload


class Session:
    """Archive answers 429 (as it did during development); forecast answers 200."""

    def __init__(self, fixture):
        self.fixture, self.calls = fixture, []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params))
        if url == ARCHIVE_URL:
            return Resp(429, {"error": True, "reason": "Daily API request limit exceeded."})
        return Resp(200, self.fixture)


def test_falls_back_to_forecast_and_records_it(tmp_path, fixtures_dir, monkeypatch):
    fixture = json.loads((fixtures_dir / "fixture_open_meteo_two_locations.json").read_text())
    monkeypatch.setattr("de_power.open_meteo.WEATHER_LOCATIONS", TWO)
    session = Session(fixture)
    w = Window(dt.date(2026, 1, 1), dt.date(2026, 12, 10))
    result = fetch_weather(session, w, locations=TWO, raw_dir=tmp_path, today=dt.date(2026, 12, 11))
    assert result.endpoint == "forecast"
    # forecast window is clipped to the endpoint's ~3 months of history
    assert result.obtained_start == dt.date(2026, 9, 11)
    assert result.obtained_end == dt.date(2026, 12, 10)
    assert "429" in result.note
    assert [c[0] for c in session.calls] == [ARCHIVE_URL, FORECAST_URL]
    assert (result.frame["endpoint"] == "forecast").all()


def test_no_fallback_possible_for_old_windows(tmp_path, fixtures_dir):
    fixture = json.loads((fixtures_dir / "fixture_open_meteo_two_locations.json").read_text())
    w = Window(dt.date(2024, 1, 1), dt.date(2024, 1, 31))
    with pytest.raises(OpenMeteoError):
        fetch_weather(
            Session(fixture), w, locations=TWO, raw_dir=tmp_path, today=dt.date(2026, 12, 11)
        )
