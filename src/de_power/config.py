"""Static configuration: series catalogue, weather locations, default window.

Everything that a reader might want to change lives here, in one place.
"""

from __future__ import annotations

import datetime as dt
import os
from dataclasses import dataclass
from pathlib import Path

# The repository root (holds dbt/ and config/). Derived from this file's
# location for a source checkout; set DE_POWER_HOME when the package is
# installed elsewhere (the Docker image does).
PROJECT_ROOT = Path(os.environ.get("DE_POWER_HOME", Path(__file__).resolve().parents[2]))
DATA_DIR = Path(os.environ.get("DE_POWER_DATA_DIR", PROJECT_ROOT / "data"))
RAW_DIR = DATA_DIR / "raw"
SMARD_CSV_DIR = RAW_DIR / "smard"
SMARD_API_CACHE_DIR = RAW_DIR / "smard_api_cache"
OPEN_METEO_DIR = RAW_DIR / "open_meteo"
WAREHOUSE_PATH = Path(os.environ.get("DE_POWER_DB", DATA_DIR / "warehouse.duckdb"))
DBT_DIR = PROJECT_ROOT / "dbt"
OUTPUT_DIR = PROJECT_ROOT / "output"

LOCAL_TZ = "Europe/Berlin"

# Default window, in German local calendar days (inclusive on both ends).
# It covers both 2026 DST transitions: 29 March (23 h) and 25 October (25 h).
DEFAULT_START = dt.date(2026, 1, 1)
DEFAULT_END = dt.date(2026, 12, 10)


@dataclass(frozen=True)
class SmardSeries:
    key: str  # our stable identifier, used everywhere downstream
    filter_id: int  # SMARD "filter" id in the chart_data URLs
    region: str  # SMARD region code in the chart_data URLs
    feed: str  # quality-reporting group
    unit: str
    csv_label: str  # German column label in SMARD CSV downloads (before " [")


# Filter ids are the ones the smard.de chart application uses in its own
# chart_data requests. Labels are the German column names of the CSV export.
SMARD_SERIES: tuple[SmardSeries, ...] = (
    SmardSeries("lignite", 1223, "DE", "smard_generation", "MWh", "Braunkohle"),
    # Nuclear (filter 1224) is not extracted: Germany's last reactors closed on
    # 15 April 2023 and SMARD publishes no files for it after that.
    SmardSeries("wind_offshore", 1225, "DE", "smard_generation", "MWh", "Wind Offshore"),
    SmardSeries("hydro", 1226, "DE", "smard_generation", "MWh", "Wasserkraft"),
    SmardSeries(
        "other_conventional", 1227, "DE", "smard_generation", "MWh", "Sonstige Konventionelle"
    ),
    SmardSeries("other_renewable", 1228, "DE", "smard_generation", "MWh", "Sonstige Erneuerbare"),
    SmardSeries("biomass", 4066, "DE", "smard_generation", "MWh", "Biomasse"),
    SmardSeries("wind_onshore", 4067, "DE", "smard_generation", "MWh", "Wind Onshore"),
    SmardSeries("solar", 4068, "DE", "smard_generation", "MWh", "Photovoltaik"),
    SmardSeries("hard_coal", 4069, "DE", "smard_generation", "MWh", "Steinkohle"),
    SmardSeries("pumped_storage", 4070, "DE", "smard_generation", "MWh", "Pumpspeicher"),
    SmardSeries("natural_gas", 4071, "DE", "smard_generation", "MWh", "Erdgas"),
    SmardSeries("grid_load", 410, "DE", "smard_consumption", "MWh", "Netzlast"),
    SmardSeries(
        "day_ahead_price", 4169, "DE-LU", "smard_price", "EUR/MWh", "Deutschland/Luxemburg"
    ),
)
SERIES_BY_KEY = {s.key: s for s in SMARD_SERIES}


@dataclass(frozen=True)
class WeatherLocation:
    key: str
    name: str
    latitude: float
    longitude: float
    why: str


WEATHER_LOCATIONS: tuple[WeatherLocation, ...] = (
    WeatherLocation("husum", "Husum (North Sea coast)", 54.48, 9.05, "onshore wind belt"),
    WeatherLocation("kassel", "Kassel (central Germany)", 51.31, 9.48, "inland wind and solar"),
    WeatherLocation("munich", "Munich (southern Germany)", 48.14, 11.58, "southern solar"),
)

WEATHER_VARIABLES = ("temperature_2m", "wind_speed_100m", "shortwave_radiation")
