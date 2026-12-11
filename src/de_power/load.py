"""Write ingested frames into the DuckDB raw schema.

Raw tables have explicit DDL, so their types never depend on what pandas
inferred (an empty frame would otherwise produce columns of type NULL).
Tables are replaced on every ingest (full refresh). The data is small (about
400,000 rows for a year), so incremental loading would add complexity without
a real benefit here.
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd

RAW_DDL: dict[str, dict[str, str]] = {
    "smard_api_intervals": {
        "series_key": "VARCHAR",
        "region": "VARCHAR",
        "resolution": "VARCHAR",
        "interval_start_ms": "BIGINT",
        "value": "DOUBLE",
        "source_file": "VARCHAR",
    },
    "smard_csv_intervals": {
        "source_file": "VARCHAR",
        "file_row": "INTEGER",
        "series_key": "VARCHAR",
        "region": "VARCHAR",
        "resolution": "VARCHAR",
        "interval_start_local": "TIMESTAMP",
        "value": "DOUBLE",
    },
    "open_meteo_hourly": {
        "location_key": "VARCHAR",
        "latitude": "DOUBLE",
        "longitude": "DOUBLE",
        "time_utc": "VARCHAR",
        "temperature_2m": "DOUBLE",
        "wind_speed_100m": "DOUBLE",
        "shortwave_radiation": "DOUBLE",
        "endpoint": "VARCHAR",
    },
    "pipeline_window": {
        "start_local_date": "DATE",
        "end_local_date": "DATE",
        "weather_endpoint": "VARCHAR",
        "weather_obtained_start_utc_date": "DATE",
        "weather_obtained_end_utc_date": "DATE",
        "weather_note": "VARCHAR",
    },
    "ingest_log": {
        "feed": "VARCHAR",
        "status": "VARCHAR",
        "row_count": "BIGINT",
        "note": "VARCHAR",
    },
}


def connect(path: Path, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    if not read_only:
        path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path), read_only=read_only)
    # Never let the session time zone leak into conversions.
    con.execute("SET TimeZone = 'UTC'")
    return con


def replace_table(
    con: duckdb.DuckDBPyConnection, name: str, frame: pd.DataFrame, ingested_at_utc: str
) -> None:
    columns = RAW_DDL[name]
    missing = set(columns) - set(frame.columns)
    if missing:
        raise ValueError(f"raw.{name}: frame lacks columns {sorted(missing)}")
    ddl = ", ".join(f"{c} {t}" for c, t in columns.items())
    con.execute("CREATE SCHEMA IF NOT EXISTS raw")
    con.execute(f"CREATE OR REPLACE TABLE raw.{name} ({ddl}, _ingested_at_utc TIMESTAMP)")
    if len(frame):
        con.register("_frame", frame[list(columns)])
        select = ", ".join(f"CAST({c} AS {t})" for c, t in columns.items())
        con.execute(
            f"INSERT INTO raw.{name} SELECT {select}, CAST(? AS TIMESTAMP) FROM _frame",
            [ingested_at_utc],
        )
        con.unregister("_frame")
