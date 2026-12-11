/*
  Align Open-Meteo to the same hourly intervals as SMARD.

  A SMARD hour is the interval [H, H+1h), labelled by its start H (UTC here).
  Open-Meteo's variables are not all stamped the same way:
    * wind_speed_100m and temperature_2m are instantaneous at the timestamp.
      The interval value is the mean of the readings at H and H+1h.
    * shortwave_radiation is the mean over the preceding hour, so the reading
      stamped H+1h describes [H, H+1h).
  Joining every variable naively on H would shift radiation by one hour.

  Only hours whose both bounding readings exist are kept. The gap test catches
  any hour lost this way.
*/
with obs as (
    select * from {{ ref('stg_open_meteo__hourly') }}
),

w as (
    select * from {{ ref('int_pipeline__window') }}
)

select
    start_obs.location_key,
    start_obs.observed_at_utc as hour_utc,
    (start_obs.wind_speed_100m_ms + end_obs.wind_speed_100m_ms) / 2 as wind_speed_100m_ms,
    (start_obs.temperature_2m_c + end_obs.temperature_2m_c) / 2 as temperature_2m_c,
    end_obs.shortwave_radiation_wm2 as shortwave_radiation_wm2,
    start_obs.endpoint
from obs as start_obs
inner join obs as end_obs
    on end_obs.location_key = start_obs.location_key
    and end_obs.observed_at_utc = start_obs.observed_at_utc + interval 1 hour
cross join w
where start_obs.observed_at_utc >= {{ unambiguous_local_to_utc('cast(w.weather_start_local_date as timestamp)') }}
  and start_obs.observed_at_utc < {{ unambiguous_local_to_utc('cast(w.weather_end_local_date + 1 as timestamp)') }}
