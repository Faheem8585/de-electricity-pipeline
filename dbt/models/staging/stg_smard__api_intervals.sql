-- SMARD chart_data rows, typed. Epoch milliseconds become a UTC timestamp.
select
    series_key,
    region as region_key,
    resolution,
    {{ epoch_ms_to_utc('interval_start_ms') }} as interval_start_utc,
    cast(value as double) as value,
    source_file,
    'api' as data_origin
from {{ source('raw', 'smard_api_intervals') }}
