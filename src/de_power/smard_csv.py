"""Parser for CSV files downloaded by hand from smard.de.

SMARD's CSV export is German-formatted, and naive parsing gives wrong numbers
without raising an error:

* separator is ";" (not ",")
* decimal mark is "," and thousands separator is "." -> "1.234,5" is 1234.5
  (pandas' default would read "1.234" as 1.234, a 1000x error)
* missing values are "-" (but "-5,3" is a valid negative price)
* dates are day.month.year -> "03.04.2026" is 3 April, not 4 March
* timestamps are German local time (CET/CEST) without an offset. In the
  October DST change, 02:00-02:59 appears twice. In March, 02:00-02:59
  does not appear at all.

This module only parses. It turns text into numbers and naive local
timestamps, and keeps each row's position in the file. It does not convert to
UTC. That happens in dbt (int_smard__csv_localized), where the file order is
used to tell the two 02:00 hours apart. Keeping the parse and the timezone
logic separate makes each one testable on its own.

Two header layouts are supported:
* current: "Datum von;Datum bis;<series> [MWh] ..."
* older:   "Datum;Anfang;Ende;<series> [MWh] ..."
"""

from __future__ import annotations

import datetime as dt
import logging
import re
from pathlib import Path

import pandas as pd

from de_power.config import SMARD_SERIES, SmardSeries

log = logging.getLogger(__name__)

_NUMBER_RE = re.compile(r"^-?\d{1,3}(\.\d{3})*(,\d+)?$|^-?\d+(,\d+)?$")
_MISSING = {"", "-", "–", "n/a", "N/A"}


CSV_COLUMNS = [
    "source_file",
    "file_row",
    "series_key",
    "region",
    "resolution",
    "interval_start_local",
    "value",
]


class SmardCsvError(ValueError):
    pass


def parse_german_number(text: str | None) -> float | None:
    """Parse a German-formatted number. Returns None for SMARD's missing marker.

    Strict on purpose: anything that is not a well-formed German number raises,
    instead of being guessed.
    """
    if text is None:
        return None
    s = text.strip()
    if s in _MISSING:
        return None
    if not _NUMBER_RE.match(s):
        raise SmardCsvError(f"not a German-formatted number: {text!r}")
    return float(s.replace(".", "").replace(",", "."))


def parse_german_datetime(date_text: str, time_text: str | None = None) -> dt.datetime:
    """Parse 'DD.MM.YYYY HH:MM' (or date and time given separately).

    Returns a naive datetime in German local time. No timezone is attached,
    because the text alone cannot say which of two October 02:00s it is.
    """
    text = date_text.strip() if time_text is None else f"{date_text.strip()} {time_text.strip()}"
    try:
        return dt.datetime.strptime(text, "%d.%m.%Y %H:%M")
    except ValueError as exc:
        raise SmardCsvError(f"not a German date-time 'DD.MM.YYYY HH:MM': {text!r}") from exc


def match_series(column: str, catalogue: tuple[SmardSeries, ...] = SMARD_SERIES) -> SmardSeries:
    """Map a CSV column header like 'Wind Onshore [MWh] Berechnete Auflösungen'."""
    label = column.split("[", 1)[0].strip()
    for series in catalogue:
        if label == series.csv_label:
            return series
    raise KeyError(label)


def _detect_resolution(starts: pd.Series) -> str:
    diffs = starts.drop_duplicates().sort_values().diff().dropna()
    if diffs.empty:
        raise SmardCsvError("cannot detect resolution from fewer than two timestamps")
    minutes = int(diffs.mode().iloc[0].total_seconds() // 60)
    if minutes == 15:
        return "quarterhour"
    if minutes == 60:
        return "hour"
    raise SmardCsvError(f"unsupported resolution of {minutes} minutes")


def parse_smard_csv(path: Path) -> pd.DataFrame:
    """Parse one SMARD CSV export into long format.

    Columns: source_file, file_row, series_key, region, resolution,
    interval_start_local (naive local time), value.
    """
    # Read everything as text. Type conversion is done here, explicitly.
    raw = pd.read_csv(path, sep=";", dtype=str, keep_default_na=False, encoding="utf-8-sig")
    raw.columns = [c.strip() for c in raw.columns]
    if {"Datum von", "Datum bis"} <= set(raw.columns):
        starts = raw["Datum von"].map(parse_german_datetime)
        time_cols = {"Datum von", "Datum bis"}
    elif {"Datum", "Anfang"} <= set(raw.columns):
        starts = pd.Series(
            [parse_german_datetime(d, t) for d, t in zip(raw["Datum"], raw["Anfang"], strict=True)]
        )
        time_cols = {"Datum", "Anfang", "Ende"}
    else:
        raise SmardCsvError(f"{path.name}: unrecognised header {list(raw.columns)[:4]}")

    resolution = _detect_resolution(starts)
    frames = []
    for column in raw.columns:
        if column in time_cols or not column:
            continue
        try:
            series = match_series(column)
        except KeyError:
            log.warning("%s: skipping unknown column %r", path.name, column)
            continue
        frames.append(
            pd.DataFrame(
                {
                    "source_file": path.name,
                    "file_row": range(1, len(raw) + 1),
                    "series_key": series.key,
                    "region": series.region,
                    "resolution": resolution,
                    "interval_start_local": starts.values,
                    "value": [parse_german_number(v) for v in raw[column]],
                }
            )
        )
    if not frames:
        raise SmardCsvError(f"{path.name}: no known SMARD series columns")
    out = pd.concat(frames, ignore_index=True)
    out["value"] = out["value"].astype("float64")
    out["interval_start_local"] = pd.to_datetime(out["interval_start_local"])
    return out


def load_csv_dir(directory: Path) -> pd.DataFrame:
    files = sorted(directory.glob("*.csv"))
    if not files:
        return pd.DataFrame(columns=CSV_COLUMNS)
    return pd.concat([parse_smard_csv(f) for f in files], ignore_index=True)
