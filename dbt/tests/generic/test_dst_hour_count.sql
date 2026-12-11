/*
  THE CENTRAL TEST OF THIS PROJECT.

  Every German local calendar day in the window must contain exactly 24
  hourly rows. The exceptions are the DST transition days: the last Sunday of
  March has 23 hours (02:00 local does not exist) and the last Sunday of
  October has 25 (02:00 local happens twice).

  Why this matters: SMARD publishes in German local time, Open-Meteo in UTC.
  A join or aggregation on local timestamps silently duplicates an hour in
  October and drops one in March. A year then has 8,759 or 8,761 rows instead
  of 8,760, and nothing looks broken.

  How it checks:
  * Rows are counted per local day (converted from the UTC column), and per
    group (for example per energy source), so one broken series cannot hide
    behind the others.
  * The expected count comes from the EU calendar rule, not from the time zone
    database the models use. If the conversion logic and the calendar rule
    disagree, the test fails.
  * Every day in the window is checked, including days with no rows at all,
    and any row outside the window fails too.

  Arguments:
    column_name        UTC hour column (naive TIMESTAMP meaning UTC)
    group_by_columns   list of columns; counts are checked per group
    window             'smard' (the run window) or 'weather' (weather coverage)
*/
{% test dst_hour_count(model, column_name, group_by_columns=[], window='smard') %}

{%- set groups = group_by_columns | join(', ') -%}
{%- set start_col = 'weather_start_local_date' if window == 'weather' else 'start_local_date' -%}
{%- set end_col = 'weather_end_local_date' if window == 'weather' else 'end_local_date' -%}

with win as (
    select {{ start_col }} as first_day, {{ end_col }} as last_day
    from {{ ref('int_pipeline__window') }}
),

days as (
    select cast(unnest(generate_series(
        cast(first_day as timestamp), cast(last_day as timestamp), interval 1 day
    )) as date) as local_date
    from win
),

grps as (
    select distinct {{ groups if groups else "'all' as grp" }}
    from {{ model }}
),

counts as (
    select
        {{ groups ~ ',' if groups }}
        cast({{ utc_to_local(column_name) }} as date) as local_date,
        count(*) as actual_hours
    from {{ model }}
    where {{ column_name }} is not null
    group by all
),

expected as (
    select
        grps.*,
        days.local_date,
        {{ expected_hours_in_local_day('days.local_date') }} as expected_hours
    from grps
    cross join days
),

in_window_mismatches as (
    select
        e.*,
        coalesce(c.actual_hours, 0) as actual_hours,
        'wrong hour count for local day' as problem
    from expected as e
    left join counts as c
        on e.local_date = c.local_date
        {% for col in group_by_columns %} and e.{{ col }} = c.{{ col }}{% endfor %}
    where coalesce(c.actual_hours, 0) <> e.expected_hours
),

outside_window as (
    select
        {% for col in group_by_columns %}c.{{ col }}, {% endfor %}
        {{ "'all' as grp," if not groups }}
        c.local_date,
        null as expected_hours,
        c.actual_hours,
        'rows outside the window' as problem
    from counts as c
    cross join win
    where c.local_date < win.first_day or c.local_date > win.last_day
)

select * from in_window_mismatches
union all by name
select * from outside_window

{% endtest %}
