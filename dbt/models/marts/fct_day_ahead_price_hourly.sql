-- Grain: one row per UTC hour and bidding zone.
-- Since 1 October 2025 the day-ahead market clears in quarter-hours. The
-- hourly price here is the simple mean of the four quarter-hour prices.
select
    hour_utc,
    region_key as bidding_zone_key,
    value as price_eur_mwh_mean,
    interval_min as price_eur_mwh_min,
    interval_max as price_eur_mwh_max,
    intervals_with_value,
    intervals_expected,
    is_complete,
    source_resolution,
    data_origin
from {{ ref('int_smard__hourly') }}
where flow_type = 'price'
