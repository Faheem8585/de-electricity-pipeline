/*
  No series may have a gap longer than `max_missing_hours` consecutive hours.

  A gap is a run of hours with no non-null value between two observed hours.
  The window start and end count as boundaries, so a series that starts late
  or stops early is also a gap. Hours listed in the reviewed exceptions seed
  (known_source_gaps) are treated as accounted for, when exception_key_column
  is given. Exceptions are explicit, versioned and shown on the dashboard.

  Arguments:
    column_name          UTC hour column
    partition_by         column identifying the series
    value_column         a row counts as observed only if this is not null
    max_missing_hours    allowed consecutive missing hours (default 1)
    window               'smard' or 'weather'
    exception_key_column column matching known_source_gaps.series_key, or none
*/
{% test max_missing_hours(model, column_name, partition_by, value_column,
                          max_missing_hours=1, window='smard',
                          exception_key_column=none) %}

{%- set start_col = 'weather_start_local_date' if window == 'weather' else 'start_local_date' -%}
{%- set end_col = 'weather_end_local_date' if window == 'weather' else 'end_local_date' -%}

with win as (
    select
        {{ unambiguous_local_to_utc('cast(' ~ start_col ~ ' as timestamp)') }} as first_hour_utc,
        {{ unambiguous_local_to_utc('cast(' ~ end_col ~ ' + 1 as timestamp)') }} as end_utc_exclusive
    from {{ ref('int_pipeline__window') }}
),

parts as (
    select distinct {{ partition_by }} as series from {{ model }}
),

observed as (
    select {{ partition_by }} as series, {{ column_name }} as hour_utc
    from {{ model }}
    where {{ value_column }} is not null
    {% if exception_key_column %}
    union
    select p.series, unnest(generate_series(
        {{ unambiguous_local_to_utc('cast(g.first_local_date as timestamp)') }},
        {{ unambiguous_local_to_utc('cast(g.last_local_date + 1 as timestamp)') }} - interval 1 hour,
        interval 1 hour
    )) as hour_utc
    from {{ ref('known_source_gaps') }} as g
    inner join parts as p on p.series = g.series_key
    {% endif %}
),

bounded as (
    select series, hour_utc from observed
    union all
    select p.series, w.first_hour_utc - interval 1 hour from parts as p cross join win as w
    union all
    select p.series, w.end_utc_exclusive from parts as p cross join win as w
),

steps as (
    select
        series,
        hour_utc as last_observed_utc,
        lead(hour_utc) over (partition by series order by hour_utc) as next_observed_utc
    from bounded
)

select
    series,
    last_observed_utc,
    next_observed_utc,
    date_diff('hour', last_observed_utc, next_observed_utc) - 1 as missing_hours
from steps
where next_observed_utc is not null
  and date_diff('hour', last_observed_utc, next_observed_utc) - 1 > {{ max_missing_hours }}

{% endtest %}
