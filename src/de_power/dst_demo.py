"""Show, on the real data in the warehouse, what naive local-time handling does.

Run with `de-power dst-demo` after a successful build. Prints three numbers
for each DST day: the correct UTC-based model, and two common naive approaches.

Naive A: aggregate quarter-hours to hours on the local wall clock.
         October: the two 02:00 hours are merged into one row with double energy.
Naive B: join generation and weather on the local wall-clock hour.
         October: 2 x 2 rows at 02:00 match each other, so the hour is duplicated.
Naive C: build a calendar of 24 local hours per day and left join onto it.
         March: the calendar has a 02:00 that never existed (an empty row).
         October: the single 02:00 calendar row matches two data rows.
"""

from __future__ import annotations

from de_power import load
from de_power.config import WAREHOUSE_PATH

SQL = """
with q as (  -- wind onshore quarter-hours as published, in local wall-clock time
    select timezone('Europe/Berlin', timezone('UTC', interval_start_utc)) as local_ts,
           interval_start_utc, value
    from intermediate.int_smard__intervals
    where series_key = 'wind_onshore'
),
naive_a as (  -- truncate on local time, group by the wall-clock hour
    select date_trunc('hour', local_ts) as local_hour, sum(value) as mwh
    from q group by 1
),
gen_local as (  -- correct hourly values, but keyed by wall-clock hour
    select t.hour_local, f.energy_mwh
    from marts.fct_electricity_hourly f join marts.dim_time t using (hour_utc)
    where f.energy_source_key = 'wind_onshore'
),
wx_local as (
    select timezone('Europe/Berlin', timezone('UTC', hour_utc)) as hour_local, wind_speed_100m_ms
    from intermediate.int_open_meteo__hourly_aligned where location_key = 'husum'
),
naive_b as (
    select g.hour_local, g.energy_mwh from gen_local g join wx_local w using (hour_local)
),
naive_spine as (  -- 24 wall-clock hours every day, as a naive calendar would have
    select unnest(generate_series(timestamp '2026-03-29 00:00', timestamp '2026-03-29 23:00',
                                  interval 1 hour)) as hour_local
    union all
    select unnest(generate_series(timestamp '2026-10-25 00:00', timestamp '2026-10-25 23:00',
                                  interval 1 hour))
),
naive_c as (
    select s.hour_local, g.energy_mwh from naive_spine s left join gen_local g using (hour_local)
),
correct as (
    select t.local_date, f.energy_mwh from marts.mart_wind_weather_hourly m
    join marts.dim_time t using (hour_utc)
    join marts.fct_electricity_hourly f on f.hour_utc = m.hour_utc
         and f.energy_source_key = 'wind_onshore'
)
select
    d.local_date,
    (select count(*) from correct c where c.local_date = d.local_date) as correct_rows,
    (select round(sum(energy_mwh)) from correct c
      where c.local_date = d.local_date) as correct_mwh,
    (select count(*) from naive_a a
      where cast(a.local_hour as date) = d.local_date) as naive_a_rows,
    (select round(sum(mwh)) from naive_a a
      where cast(a.local_hour as date) = d.local_date) as naive_a_mwh,
    (select count(*) from naive_b b
      where cast(b.hour_local as date) = d.local_date) as naive_b_rows,
    (select round(sum(energy_mwh)) from naive_b b
      where cast(b.hour_local as date) = d.local_date) as naive_b_mwh,
    (select count(*) from naive_c c
      where cast(c.hour_local as date) = d.local_date) as naive_c_rows,
    (select count(*) filter (where energy_mwh is null) from naive_c c
      where cast(c.hour_local as date) = d.local_date) as naive_c_empty_rows
from (select distinct local_date from marts.dim_time where is_dst_transition_day) d
order by 1
"""

TOTALS_SQL = """
select
    (select count(*) from marts.dim_time) as utc_hours_in_window,
    (select count(distinct hour_local) from marts.dim_time) as distinct_local_wall_clock_hours
"""


def main() -> int:
    con = load.connect(WAREHOUSE_PATH, read_only=True)
    try:
        print(con.sql(SQL).df().to_string(index=False))
        print()
        print(con.sql(TOTALS_SQL).df().to_string(index=False))
    finally:
        con.close()
    return 0
