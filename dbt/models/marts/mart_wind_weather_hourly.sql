/*
  Wind and solar generation next to weather, one row per UTC hour, for the
  hours that weather covers completely. The join is on hour_utc only.

  Weather is three point locations, not an area average over Germany's wind
  fleet. Treat the relationship as indicative, not as a model of output.
*/
with gen as (
    select
        hour_utc,
        max(case when energy_source_key = 'wind_onshore' then energy_mwh end) as wind_onshore_mwh,
        max(case when energy_source_key = 'wind_offshore' then energy_mwh end) as wind_offshore_mwh,
        max(case when energy_source_key = 'solar' then energy_mwh end) as solar_mwh,
        max(case when energy_source_key = 'grid_load' then energy_mwh end) as grid_load_mwh
    from {{ ref('fct_electricity_hourly') }}
    where region_key = 'DE'
    group by hour_utc
),

wx as (
    select
        hour_utc,
        avg(wind_speed_100m_ms) as wind_speed_100m_ms_mean,
        max(case when location_key = 'husum' then wind_speed_100m_ms end) as wind_speed_100m_ms_husum,
        max(case when location_key = 'kassel' then wind_speed_100m_ms end) as wind_speed_100m_ms_kassel,
        max(case when location_key = 'munich' then wind_speed_100m_ms end) as wind_speed_100m_ms_munich,
        avg(shortwave_radiation_wm2) as shortwave_radiation_wm2_mean,
        avg(temperature_2m_c) as temperature_2m_c_mean,
        count(*) as locations_reporting,
        min(endpoint) as weather_endpoint
    from {{ ref('int_open_meteo__hourly_aligned') }}
    group by hour_utc
)

select
    t.hour_utc,
    t.hour_label_local,
    t.local_date,
    gen.wind_onshore_mwh,
    gen.wind_offshore_mwh,
    gen.wind_onshore_mwh + gen.wind_offshore_mwh as wind_total_mwh,
    gen.solar_mwh,
    gen.grid_load_mwh,
    wx.wind_speed_100m_ms_mean,
    wx.wind_speed_100m_ms_husum,
    wx.wind_speed_100m_ms_kassel,
    wx.wind_speed_100m_ms_munich,
    wx.shortwave_radiation_wm2_mean,
    wx.temperature_2m_c_mean,
    wx.locations_reporting,
    wx.weather_endpoint
from wx
inner join {{ ref('dim_time') }} as t on wx.hour_utc = t.hour_utc
left join gen on wx.hour_utc = gen.hour_utc
