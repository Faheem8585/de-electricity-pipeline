"""Ingestion step: SMARD (API and/or CSV) and Open-Meteo into raw tables."""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from de_power import load
from de_power.config import (
    OPEN_METEO_DIR,
    SMARD_API_CACHE_DIR,
    SMARD_CSV_DIR,
    SMARD_SERIES,
)
from de_power.http import make_session
from de_power.open_meteo import fetch_weather
from de_power.smard_api import fetch_series
from de_power.smard_csv import load_csv_dir
from de_power.window import Window

log = logging.getLogger(__name__)


@dataclass
class IngestOptions:
    window: Window
    warehouse: Path
    use_smard_api: bool = True
    use_weather: bool = True
    smard_csv_dir: Path = SMARD_CSV_DIR
    smard_cache_dir: Path = SMARD_API_CACHE_DIR
    weather_dir: Path = OPEN_METEO_DIR
    log_rows: list[dict] = field(default_factory=list)


def _log(opts: IngestOptions, feed: str, status: str, rows: int, note: str) -> None:
    level = logging.INFO if status == "ok" else logging.WARNING
    log.log(level, "%s: %s, %d rows. %s", feed, status, rows, note)
    opts.log_rows.append({"feed": feed, "status": status, "row_count": rows, "note": note})


def run_ingest(opts: IngestOptions) -> None:
    session = make_session()

    # SMARD via chart_data JSON
    api_frames = []
    if opts.use_smard_api:
        for series in SMARD_SERIES:
            try:
                frame = fetch_series(session, series, opts.window, opts.smard_cache_dir)
                api_frames.append(frame)
                _log(opts, f"smard_api:{series.key}", "ok", len(frame), "chart_data JSON")
            except Exception as exc:  # noqa: BLE001 - recorded, and the gate fails on gaps
                _log(opts, f"smard_api:{series.key}", "failed", 0, str(exc))
    else:
        _log(opts, "smard_api", "skipped", 0, "disabled by option")
    api = (
        pd.concat(api_frames, ignore_index=True)
        if api_frames
        else pd.DataFrame(columns=list(load.RAW_DDL["smard_api_intervals"]))
    )

    # SMARD via manually downloaded CSV files
    csv = load_csv_dir(opts.smard_csv_dir)
    n_files = csv["source_file"].nunique() if len(csv) else 0
    _log(opts, "smard_csv", "ok", len(csv), f"{n_files} file(s) in {opts.smard_csv_dir}")

    # Open-Meteo
    weather = pd.DataFrame(columns=list(load.RAW_DDL["open_meteo_hourly"]))
    weather_meta = {
        "weather_endpoint": None,
        "weather_obtained_start_utc_date": None,
        "weather_obtained_end_utc_date": None,
        "weather_note": "weather disabled",
    }
    if opts.use_weather:
        try:
            result = fetch_weather(session, opts.window, raw_dir=opts.weather_dir)
            weather = result.frame
            weather_meta = {
                "weather_endpoint": result.endpoint,
                "weather_obtained_start_utc_date": result.obtained_start,
                "weather_obtained_end_utc_date": result.obtained_end,
                "weather_note": result.note,
            }
            _log(opts, "open_meteo", "ok", len(weather), result.note)
        except Exception as exc:  # noqa: BLE001
            weather_meta["weather_note"] = str(exc)
            _log(opts, "open_meteo", "failed", 0, str(exc))

    window = pd.DataFrame(
        [
            {
                "start_local_date": opts.window.start_local_date,
                "end_local_date": opts.window.end_local_date,
                **weather_meta,
            }
        ]
    )
    now = dt.datetime.now(dt.UTC).replace(tzinfo=None).isoformat()
    con = load.connect(opts.warehouse)
    try:
        con.execute("BEGIN")
        load.replace_table(con, "smard_api_intervals", api, now)
        load.replace_table(con, "smard_csv_intervals", csv, now)
        load.replace_table(con, "open_meteo_hourly", weather, now)
        load.replace_table(con, "pipeline_window", window, now)
        load.replace_table(con, "ingest_log", pd.DataFrame(opts.log_rows), now)
        con.execute("COMMIT")
    finally:
        con.close()
