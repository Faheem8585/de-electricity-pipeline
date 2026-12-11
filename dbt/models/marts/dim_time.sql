/*
  One row per UTC hour in the window. hour_utc is the key every fact uses.
  Local time columns are for presentation and grouping only. hour_local is not
  unique: in October the local 02:00 hour appears twice (once CEST, once CET).
  Use hour_label_local when a unique human-readable label is needed.
*/
with w as (
    select * from {{ ref('int_pipeline__window') }}
),

hours as (
    select unnest(generate_series(
        window_start_utc, window_end_utc_exclusive - interval 1 hour, interval 1 hour
    )) as hour_utc
    from w
),

localized as (
    select
        hour_utc,
        {{ utc_to_local('hour_utc') }} as hour_local
    from hours
)

select
    hour_utc,
    hour_local,
    cast(hour_local as date) as local_date,
    hour(hour_local) as local_hour,
    date_diff('minute', hour_utc, hour_local) as utc_offset_minutes,
    case date_diff('minute', hour_utc, hour_local) when 60 then 'CET' when 120 then 'CEST' end
        as tz_abbreviation,
    strftime(hour_local, '%Y-%m-%d %H:%M ')
        || case date_diff('minute', hour_utc, hour_local) when 60 then 'CET' else 'CEST' end
        as hour_label_local,
    count(*) over (partition by cast(hour_local as date)) as hours_in_local_day,
    count(*) over (partition by cast(hour_local as date)) <> 24 as is_dst_transition_day,
    year(hour_local) as local_year,
    month(hour_local) as local_month,
    isodow(hour_local) as local_iso_day_of_week,
    isodow(hour_local) in (6, 7) as is_weekend
from localized
