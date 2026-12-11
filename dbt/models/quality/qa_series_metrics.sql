/*
  Per-series data quality metrics, read by the quality gate and the dashboard.
  One row per SMARD series and per weather location.

  expected_hours comes from dim_time (the window's real hour count, DST
  included), so a missing or duplicated hour shows up here as well.
*/
with t as (
    select hour_utc, local_date from {{ ref('dim_time') }}
),

w as (
    select * from {{ ref('int_pipeline__window') }}
),

exceptions as (
    select g.series_key, t.hour_utc
    from {{ ref('known_source_gaps') }} as g
    inner join t on t.local_date between g.first_local_date and g.last_local_date
),

smard_series as (
    select series_key, feed from {{ ref('smard_series') }}
),

smard_grid as (
    select s.series_key, s.feed, t.hour_utc, h.value, h.hour_utc is not null as has_row,
           e.hour_utc is not null as is_accepted_exception
    from smard_series as s
    cross join t
    left join {{ ref('int_smard__hourly') }} as h
        on h.series_key = s.series_key and h.hour_utc = t.hour_utc
    left join exceptions as e
        on e.series_key = s.series_key and e.hour_utc = t.hour_utc
),

weather_grid as (
    select
        l.location_key as series_key,
        'open_meteo' as feed,
        t.hour_utc,
        case when a.wind_speed_100m_ms is not null and a.temperature_2m_c is not null
             and a.shortwave_radiation_wm2 is not null then 1.0 end as value,
        a.hour_utc is not null as has_row,
        false as is_accepted_exception
    from {{ ref('weather_locations') }} as l
    cross join t
    cross join w
    left join {{ ref('int_open_meteo__hourly_aligned') }} as a
        on a.location_key = l.location_key and a.hour_utc = t.hour_utc
    where t.local_date between w.weather_start_local_date and w.weather_end_local_date
),

grid as (
    select * from smard_grid
    union all
    select * from weather_grid
),

runs as (
    -- consecutive missing hours: gaps-and-islands on the hour grid
    select
        *,
        value is null as is_missing,
        row_number() over (partition by series_key order by hour_utc)
          - row_number() over (partition by series_key, value is null order by hour_utc) as run_id
    from grid
),

missing_runs as (
    select series_key, run_id, count(*) as run_hours,
           bool_and(is_accepted_exception) as fully_accepted
    from runs
    where is_missing
    group by series_key, run_id
)

select
    g.feed,
    g.series_key,
    count(*) as expected_hours,
    count(*) filter (where g.has_row) as hours_with_row,
    count(*) filter (where g.value is not null) as hours_with_value,
    count(*) filter (where g.value is null and g.is_accepted_exception) as accepted_exception_hours,
    round(100.0 * count(*) filter (where g.value is not null) / count(*), 3) as completeness_pct,
    coalesce(max(m.run_hours), 0) as longest_missing_run_hours,
    coalesce(max(m.run_hours) filter (where not m.fully_accepted), 0)
        as longest_unaccepted_missing_run_hours,
    min(g.hour_utc) filter (where g.value is not null) as first_hour_utc,
    max(g.hour_utc) filter (where g.value is not null) as last_hour_utc
from runs as g
left join missing_runs as m on g.series_key = m.series_key and g.run_id = m.run_id and g.is_missing
group by g.feed, g.series_key
