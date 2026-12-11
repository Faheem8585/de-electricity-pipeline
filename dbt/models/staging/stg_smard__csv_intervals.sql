-- SMARD CSV rows, typed. Still in German local time on purpose: turning local
-- time into UTC needs the file order and lives in int_smard__csv_localized.
select
    source_file,
    cast(file_row as integer) as file_row,
    series_key,
    region as region_key,
    resolution,
    cast(interval_start_local as timestamp) as interval_start_local,
    cast(value as double) as value,
    'csv' as data_origin
from {{ source('raw', 'smard_csv_intervals') }}
