-- All SMARD intervals from both ingestion paths, in UTC, inside the window.
-- If two CSV files contain the same interval, the file that sorts last by
-- name wins (name your re-downloads so the newest sorts last).
with api as (
    select series_key, region_key, resolution, interval_start_utc, value, data_origin, source_file
    from {{ ref('stg_smard__api_intervals') }}
),

csv as (
    select series_key, region_key, resolution, interval_start_utc, value, data_origin, source_file
    from {{ ref('int_smard__csv_localized') }}
    where interval_start_utc is not null
),

unioned as (
    select * from api
    union all
    select * from csv
),

window_bounds as (
    select window_start_utc, window_end_utc_exclusive from {{ ref('int_pipeline__window') }}
)

select u.*
from unioned as u
cross join window_bounds as w
where u.interval_start_utc >= w.window_start_utc
  and u.interval_start_utc < w.window_end_utc_exclusive
qualify row_number() over (
    partition by u.series_key, u.data_origin, u.interval_start_utc
    order by u.source_file desc
) = 1
