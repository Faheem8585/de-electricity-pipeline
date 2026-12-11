-- Grain: one row per UTC hour, region and energy source.
-- Generation by source plus total consumption (grid load), in MWh.
select
    hour_utc,
    region_key,
    energy_source_key,
    flow_type,
    value as energy_mwh,
    intervals_with_value,
    intervals_expected,
    is_complete,
    source_resolution,
    data_origin
from {{ ref('int_smard__hourly') }}
where flow_type in ('generation', 'consumption')
