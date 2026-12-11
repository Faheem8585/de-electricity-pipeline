/*
  Align SMARD to hourly grain, in UTC.

  * Energy (MWh per interval) is summed: four quarter-hours make one hour.
    Checked against SMARD's own hourly files: the sums match to 0.02 MWh.
  * Price (EUR/MWh) is the simple mean of the quarter-hour prices. A
    volume-weighted mean would be more correct, but SMARD does not publish
    the traded volume per quarter-hour.
  * An hour is only given a value if every interval in it has a value. A
    partial sum would quietly understate energy.

  Truncating a UTC timestamp to the hour is safe because German UTC offsets
  are whole hours. Truncating local time would merge the two October 02:00
  hours into one.

  When both the API and a CSV cover an hour, a complete hour wins over an
  incomplete one, then the API wins over the CSV.
*/
with intervals as (
    select * from {{ ref('int_smard__intervals') }}
),

series as (
    select * from {{ ref('smard_series') }}
),

per_origin as (
    select
        series_key,
        data_origin,
        resolution,
        date_trunc('hour', interval_start_utc) as hour_utc,
        case resolution when 'quarterhour' then 4 when 'hour' then 1 end as intervals_expected,
        count(*) as interval_rows,
        count(value) as intervals_with_value,
        sum(value) as value_sum,
        avg(value) as value_mean,
        min(value) as value_min,
        max(value) as value_max
    from intervals
    group by all
),

chosen as (
    select *
    from per_origin
    qualify row_number() over (
        partition by series_key, hour_utc
        order by
            (intervals_with_value = intervals_expected) desc,
            case data_origin when 'api' then 0 else 1 end
    ) = 1
)

select
    c.series_key,
    s.feed,
    s.region_key,
    s.energy_source_key,
    s.flow_type,
    s.unit,
    c.hour_utc,
    c.data_origin,
    c.resolution as source_resolution,
    c.intervals_expected,
    c.intervals_with_value,
    c.intervals_with_value = c.intervals_expected as is_complete,
    case
        when c.intervals_with_value = c.intervals_expected then
            case s.aggregation when 'sum' then c.value_sum when 'mean' then c.value_mean end
    end as value,
    case when c.intervals_with_value = c.intervals_expected then c.value_min end as interval_min,
    case when c.intervals_with_value = c.intervals_expected then c.value_max end as interval_max
from chosen as c
inner join series as s on c.series_key = s.series_key
