"""End-to-end test of the CSV path: fixture CSV -> raw -> dbt -> marts.

Uses the hand-written fixture covering 24-26 October 2025 (26 October is the
25-hour day). No network: the API and weather downloads are switched off.
Runs real dbt against a temporary DuckDB file, so it takes a few seconds.
"""

import datetime as dt
import os
import shutil
import subprocess

import duckdb
import pytest

from de_power.config import DBT_DIR
from de_power.ingest import IngestOptions, run_ingest
from de_power.window import Window

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def warehouse(tmp_path_factory, request):
    root = tmp_path_factory.mktemp("it")
    csv_dir = root / "smard"
    csv_dir.mkdir()
    fixtures = request.config.rootpath / "tests" / "fixtures"
    shutil.copy(fixtures / "fixture_smard_hourly_2025-10-24_to_26.csv", csv_dir)
    db = root / "warehouse.duckdb"
    run_ingest(
        IngestOptions(
            window=Window(dt.date(2025, 10, 24), dt.date(2025, 10, 26)),
            warehouse=db,
            use_smard_api=False,
            use_weather=False,
            smard_csv_dir=csv_dir,
        )
    )
    env = {**os.environ, "DE_POWER_DB": str(db)}
    common = [
        "--project-dir",
        str(DBT_DIR),
        "--profiles-dir",
        str(DBT_DIR),
        "--target-path",
        str(root / "target"),
        "--log-path",
        str(root / "logs"),
    ]
    for cmd in (["seed", "--full-refresh"], ["run", "--exclude", "mart_wind_weather_hourly"]):
        subprocess.run(
            ["dbt", *cmd[:1], *common, *cmd[1:]], env=env, check=True, capture_output=True
        )
    dst_tests = subprocess.run(
        [
            "dbt",
            "test",
            *common,
            "--select",
            "dst_hour_count_fct_electricity_generation dim_time "
            "int_smard__csv_localized fct_day_ahead_price_hourly",
        ],
        env=env,
        capture_output=True,
        text=True,
    )
    con = duckdb.connect(str(db), read_only=True)
    yield con, dst_tests
    con.close()


def test_dst_and_key_tests_pass_on_csv_path(warehouse):
    _, result = warehouse
    assert result.returncode == 0, result.stdout[-3000:]


def test_hours_per_local_day(warehouse):
    con, _ = warehouse
    rows = con.execute("""
        select t.local_date, count(*) from marts.fct_electricity_hourly f
        join marts.dim_time t using (hour_utc)
        where f.energy_source_key = 'wind_onshore' group by 1 order by 1
    """).fetchall()
    assert [r[1] for r in rows] == [24, 24, 25]


def test_repeated_hour_maps_to_two_utc_hours(warehouse):
    con, _ = warehouse
    rows = con.execute("""
        select f.hour_utc, t.hour_label_local, f.energy_mwh
        from marts.fct_electricity_hourly f join marts.dim_time t using (hour_utc)
        where f.energy_source_key = 'wind_onshore'
          and t.local_date = date '2025-10-26' and t.local_hour = 2
        order by 1
    """).fetchall()
    assert rows == [
        (dt.datetime(2025, 10, 26, 0, 0), "2025-10-26 02:00 CEST", 15562.5),
        (dt.datetime(2025, 10, 26, 1, 0), "2025-10-26 02:00 CET", 15673.75),
    ]


def test_missing_csv_value_stays_null(warehouse):
    con, _ = warehouse
    n = con.execute("""
        select count(*) from marts.fct_electricity_hourly
        where energy_source_key = 'solar' and energy_mwh is null
    """).fetchone()[0]
    assert n == 1


def test_negative_prices_survive(warehouse):
    con, _ = warehouse
    n = con.execute(
        "select count(*) from marts.fct_day_ahead_price_hourly where price_eur_mwh_mean < 0"
    ).fetchone()[0]
    assert n == 6
