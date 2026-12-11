select
    feed,
    status,
    cast(row_count as bigint) as row_count,
    note,
    _ingested_at_utc as ingested_at_utc
from {{ source('raw', 'ingest_log') }}
