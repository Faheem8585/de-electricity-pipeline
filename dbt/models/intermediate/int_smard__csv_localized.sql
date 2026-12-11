/*
  Turn SMARD CSV local wall-clock times into UTC instants.

  German local time is UTC+1 (CET) in winter and UTC+2 (CEST) in summer.
  For each local time there are two candidate UTC instants:
      local - 2h  (valid if converting it back gives the same local time: CEST)
      local - 1h  (same check: CET)

  * Normal time: exactly one candidate is valid.
  * October change, 02:00-02:59: both are valid. The file lists the hour twice,
    in time order, so the first occurrence (by file row) is CEST and the
    second is CET.
  * March change, 02:00-02:59: neither is valid; that wall-clock time does not
    exist. SMARD does not publish it. If a file ever contained it, the row gets
    a NULL instant and the not_null test on interval_start_utc fails the build
    instead of guessing.
*/
with csv as (
    select * from {{ ref('stg_smard__csv_intervals') }}
),

candidates as (
    select
        *,
        interval_start_local - interval 2 hour as utc_if_cest,
        interval_start_local - interval 1 hour as utc_if_cet,
        row_number() over (
            partition by source_file, series_key, interval_start_local
            order by file_row
        ) as occurrence
    from csv
),

checked as (
    select
        *,
        {{ utc_to_local('utc_if_cest') }} = interval_start_local as cest_is_valid,
        {{ utc_to_local('utc_if_cet') }} = interval_start_local as cet_is_valid
    from candidates
)

select
    source_file,
    file_row,
    series_key,
    region_key,
    resolution,
    interval_start_local,
    value,
    data_origin,
    occurrence,
    cest_is_valid and cet_is_valid as is_ambiguous_local_time,
    not cest_is_valid and not cet_is_valid as is_nonexistent_local_time,
    case
        when cest_is_valid and cet_is_valid then
            case occurrence when 1 then utc_if_cest when 2 then utc_if_cet end
        when cest_is_valid and occurrence = 1 then utc_if_cest
        when cet_is_valid and occurrence = 1 then utc_if_cet
    end as interval_start_utc
from checked
