-- The run's window as UTC bounds, plus the part of it that weather covers
-- completely. Window boundaries are local midnights, which are never
-- ambiguous in Germany, so the simple conversion macro is safe here.
with w as (
    select * from {{ ref('stg_pipeline__window') }}
),

bounds as (
    select
        *,
        {{ unambiguous_local_to_utc('cast(start_local_date as timestamp)') }} as window_start_utc,
        {{ unambiguous_local_to_utc('cast(end_local_date + 1 as timestamp)') }}
            as window_end_utc_exclusive,
        cast(weather_obtained_start_utc_date as timestamp) as weather_first_obs_utc,
        -- last hourly observation the weather request returned
        cast(weather_obtained_end_utc_date as timestamp) + interval 23 hour as weather_last_obs_utc
    from w
)

select
    start_local_date,
    end_local_date,
    window_start_utc,
    window_end_utc_exclusive,
    weather_endpoint,
    weather_note,
    weather_first_obs_utc,
    weather_last_obs_utc,
    -- Weather local days: days whose every hour has both bounding observations
    -- (an hour H needs the observations at H and H+1, see the weather model).
    -- First day: the first local midnight at or after the first observation.
    greatest(
        start_local_date,
        case
            when cast({{ utc_to_local('weather_first_obs_utc') }} as time) = time '00:00'
                then cast({{ utc_to_local('weather_first_obs_utc') }} as date)
            else cast({{ utc_to_local('weather_first_obs_utc') }} as date) + 1
        end
    ) as weather_start_local_date,
    -- Last day: the day whose closing local midnight is at or before the last observation.
    least(
        end_local_date,
        cast({{ utc_to_local('weather_last_obs_utc') }} as date) - 1
    ) as weather_end_local_date
from bounds
