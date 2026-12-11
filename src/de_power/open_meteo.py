"""Client for the Open-Meteo weather APIs (free, no key).

Two endpoints are used:

* archive-api.open-meteo.com/v1/archive is the main path. It serves
  reanalysis-based historical weather back to 1940.
* api.open-meteo.com/v1/forecast is a fallback. It only serves roughly the
  last three months, and its past values are archived model output, not
  reanalysis. It is used only when the archive request fails (for example the
  shared daily rate limit is exhausted), and the endpoint actually used is
  stored on every row, so the difference stays visible downstream.

All requests use timezone=GMT, so returned timestamps are UTC.

Variable semantics, per Open-Meteo's documentation:
* temperature_2m and wind_speed_100m are instantaneous values at the timestamp.
* shortwave_radiation is the mean over the preceding hour. A value stamped
  10:00 describes 09:00-10:00. The dbt layer shifts it accordingly.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
import requests

from de_power.config import OPEN_METEO_DIR, WEATHER_LOCATIONS, WEATHER_VARIABLES, WeatherLocation
from de_power.window import Window

log = logging.getLogger(__name__)

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
FORECAST_MAX_PAST_DAYS = 92  # documented limit of the forecast API's past_days


class OpenMeteoError(RuntimeError):
    pass


@dataclass(frozen=True)
class WeatherResult:
    frame: pd.DataFrame
    endpoint: str
    requested_start: dt.date
    requested_end: dt.date
    obtained_start: dt.date
    obtained_end: dt.date
    note: str


def utc_date_range(window: Window) -> tuple[dt.date, dt.date]:
    """UTC calendar dates that cover the local-day window completely."""
    last_instant = window.end_utc_exclusive - dt.timedelta(hours=1)
    return window.start_utc.date(), last_instant.date()


def _request(
    session: requests.Session,
    url: str,
    locations: tuple[WeatherLocation, ...],
    start: dt.date,
    end: dt.date,
) -> list[dict]:
    params = {
        "latitude": ",".join(str(loc.latitude) for loc in locations),
        "longitude": ",".join(str(loc.longitude) for loc in locations),
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "hourly": ",".join(WEATHER_VARIABLES),
        "timezone": "GMT",
        "wind_speed_unit": "ms",
    }
    resp = session.get(url, params=params, timeout=60)
    if resp.status_code != 200:
        try:
            reason = resp.json().get("reason", resp.text[:200])
        except ValueError:
            reason = resp.text[:200]
        raise OpenMeteoError(f"HTTP {resp.status_code} from {url}: {reason}")
    payload = resp.json()
    # One location returns an object, several return a list in request order.
    return payload if isinstance(payload, list) else [payload]


def parse_response(
    payloads: list[dict], locations: tuple[WeatherLocation, ...], endpoint: str
) -> pd.DataFrame:
    if len(payloads) != len(locations):
        raise OpenMeteoError(f"expected {len(locations)} locations, got {len(payloads)}")
    frames = []
    for loc, payload in zip(locations, payloads, strict=True):
        if payload.get("utc_offset_seconds", 0) != 0:
            raise OpenMeteoError("response is not in UTC; refusing to guess the offset")
        hourly = payload["hourly"]
        frame = pd.DataFrame({"time_utc": hourly["time"]})
        for var in WEATHER_VARIABLES:
            frame[var] = pd.to_numeric(pd.Series(hourly[var]), errors="raise").astype("float64")
        frame.insert(0, "location_key", loc.key)
        frame.insert(1, "latitude", loc.latitude)
        frame.insert(2, "longitude", loc.longitude)
        frame["endpoint"] = endpoint
        frames.append(frame)
    return pd.concat(frames, ignore_index=True)


def fetch_weather(
    session: requests.Session,
    window: Window,
    locations: tuple[WeatherLocation, ...] = WEATHER_LOCATIONS,
    raw_dir: Path = OPEN_METEO_DIR,
    today: dt.date | None = None,
) -> WeatherResult:
    today = today or dt.datetime.now(dt.UTC).date()
    start, end = utc_date_range(window)
    raw_dir.mkdir(parents=True, exist_ok=True)

    cached = raw_dir / f"archive_{start}_{end}.json"
    if cached.exists():
        payloads = json.loads(cached.read_text())
        frame = parse_response(payloads, locations, "archive")
        return WeatherResult(frame, "archive", start, end, start, end, "archive (cached)")

    try:
        payloads = _request(session, ARCHIVE_URL, locations, start, end)
        cached.write_text(json.dumps(payloads))
        frame = parse_response(payloads, locations, "archive")
        return WeatherResult(frame, "archive", start, end, start, end, "archive")
    except (OpenMeteoError, requests.RequestException) as exc:
        archive_error = str(exc)
        log.warning("Open-Meteo archive failed: %s. Trying the forecast endpoint.", exc)

    fc_start = max(start, today - dt.timedelta(days=FORECAST_MAX_PAST_DAYS - 1))
    fc_end = min(end, today - dt.timedelta(days=1))
    if fc_start > fc_end:
        raise OpenMeteoError(
            f"archive failed ({archive_error}) and the window is outside the forecast "
            "endpoint's range; no weather data obtained"
        )
    fc_cached = raw_dir / f"forecast_{fc_start}_{fc_end}.json"
    if fc_cached.exists():
        payloads = json.loads(fc_cached.read_text())
    else:
        payloads = _request(session, FORECAST_URL, locations, fc_start, fc_end)
        fc_cached.write_text(json.dumps(payloads))
    frame = parse_response(payloads, locations, "forecast")
    note = (
        f"archive unavailable ({archive_error}); forecast endpoint used for "
        f"{fc_start}..{fc_end} only"
    )
    return WeatherResult(frame, "forecast", start, end, fc_start, fc_end, note)
