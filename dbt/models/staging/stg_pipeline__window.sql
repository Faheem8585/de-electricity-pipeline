select
    cast(start_local_date as date) as start_local_date,
    cast(end_local_date as date) as end_local_date,
    weather_endpoint,
    cast(weather_obtained_start_utc_date as date) as weather_obtained_start_utc_date,
    cast(weather_obtained_end_utc_date as date) as weather_obtained_end_utc_date,
    weather_note
from {{ source('raw', 'pipeline_window') }}
