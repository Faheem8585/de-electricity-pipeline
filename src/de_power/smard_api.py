"""Client for SMARD's public chart_data JSON files.

SMARD has no documented public API. The smard.de chart application loads
static JSON files, and this module reads the same files:

    /app/chart_data/{filter}/{region}/index_{resolution}.json
        -> {"timestamps": [...]}  start of each weekly file, epoch milliseconds
    /app/chart_data/{filter}/{region}/{filter}_{region}_{resolution}_{ts}.json
        -> {"series": [[epoch_ms, value_or_null], ...]}

Timestamps are epoch milliseconds, so they are absolute instants. There is
no local-time ambiguity on this path. The interval start is the timestamp.

These URLs are not a stable contract. If SMARD changes them, use the CSV
path instead (see smard_csv.py).
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import pandas as pd
import requests

from de_power.config import SMARD_API_CACHE_DIR, SmardSeries
from de_power.window import Window

log = logging.getLogger(__name__)

BASE_URL = "https://www.smard.de/app/chart_data"
RESOLUTION = "quarterhour"
_WEEK_MS = 7 * 24 * 3600 * 1000
_POLITE_DELAY_S = 0.05


class SmardApiError(RuntimeError):
    pass


def _get_json(session: requests.Session, url: str) -> dict:
    resp = session.get(url, timeout=30)
    if resp.status_code != 200:
        raise SmardApiError(f"HTTP {resp.status_code} for {url}")
    return resp.json()


def chunks_for_window(index_timestamps: list[int], window: Window) -> list[int]:
    """Return the weekly file timestamps whose data overlaps the window.

    Each file covers [ts_i, ts_{i+1}). The last file is assumed to cover one week.
    """
    ts = sorted(index_timestamps)
    selected = []
    for i, start in enumerate(ts):
        end = ts[i + 1] if i + 1 < len(ts) else start + _WEEK_MS
        if start < window.end_ms_exclusive and end > window.start_ms:
            selected.append(start)
    return selected


def fetch_series(
    session: requests.Session,
    series: SmardSeries,
    window: Window,
    cache_dir: Path = SMARD_API_CACHE_DIR,
    now_ms: int | None = None,
) -> pd.DataFrame:
    """Download one series for the window. Returns raw rows, one per interval.

    Weekly files that ended more than two days ago are cached on disk, because
    SMARD does not change them in practice and re-downloading is impolite.
    Newer files are always fetched again.
    """
    now_ms = now_ms if now_ms is not None else int(time.time() * 1000)
    base = f"{BASE_URL}/{series.filter_id}/{series.region}"
    index = _get_json(session, f"{base}/index_{RESOLUTION}.json")
    chunks = chunks_for_window(index["timestamps"], window)
    if not chunks:
        raise SmardApiError(f"no SMARD data files overlap the window for {series.key}")

    cache_dir.mkdir(parents=True, exist_ok=True)
    frames = []
    for ts in chunks:
        name = f"{series.filter_id}_{series.region}_{RESOLUTION}_{ts}.json"
        cache_file = cache_dir / name
        if cache_file.exists():
            payload = json.loads(cache_file.read_text())
        else:
            payload = _get_json(session, f"{base}/{name}")
            if ts + _WEEK_MS + 2 * 24 * 3600 * 1000 < now_ms:
                cache_file.write_text(json.dumps(payload))
            time.sleep(_POLITE_DELAY_S)
        rows = payload.get("series") or []
        frame = pd.DataFrame(rows, columns=["interval_start_ms", "value"])
        frame["source_file"] = name
        frames.append(frame)

    df = pd.concat(frames, ignore_index=True)
    df["interval_start_ms"] = df["interval_start_ms"].astype("int64")
    df["value"] = pd.to_numeric(df["value"], errors="raise").astype("float64")
    in_window = (df["interval_start_ms"] >= window.start_ms) & (
        df["interval_start_ms"] < window.end_ms_exclusive
    )
    df = df.loc[in_window].copy()
    df.insert(0, "series_key", series.key)
    df.insert(1, "region", series.region)
    df.insert(2, "resolution", RESOLUTION)
    log.info("SMARD %s: %d rows from %d weekly files", series.key, len(df), len(chunks))
    return df
