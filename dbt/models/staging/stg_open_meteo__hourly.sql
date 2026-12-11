-- Open-Meteo rows, typed and renamed with units. The API was asked for GMT,
-- so the timestamp text is parsed as UTC without any offset arithmetic.
select
    location_key,
    cast(latitude as double) as latitude,
    cast(longitude as double) as longitude,
    strptime(time_utc, '%Y-%m-%dT%H:%M') as observed_at_utc,
    cast(temperature_2m as double) as temperature_2m_c,
    cast(wind_speed_100m as double) as wind_speed_100m_ms,
    cast(shortwave_radiation as double) as shortwave_radiation_wm2,
    endpoint
from {{ source('raw', 'open_meteo_hourly') }}
