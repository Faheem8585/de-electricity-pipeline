{#
  Timezone helpers. All timestamps in this project are naive TIMESTAMP
  values that mean UTC, and every column holding one ends in _utc.
  Local German time exists only as presentation columns ending in _local.

  DuckDB semantics used here:
    timezone('UTC', <naive timestamp>)   -> TIMESTAMPTZ, reading the value as UTC
    timezone(zone, <TIMESTAMPTZ>)        -> naive TIMESTAMP, the wall clock in zone
#}

{% macro utc_to_local(ts_utc) -%}
    timezone('{{ var("local_timezone") }}', timezone('UTC', {{ ts_utc }}))
{%- endmacro %}

{#
  Local wall-clock time to UTC. Only safe for times that exist exactly once
  in local time. Local midnight is always safe in Germany (DST changes happen
  at 02:00/03:00). For arbitrary local times use the explicit two-candidate
  logic in int_smard__csv_localized instead.
#}
{% macro unambiguous_local_to_utc(ts_local) -%}
    timezone('UTC', timezone('{{ var("local_timezone") }}', {{ ts_local }}))
{%- endmacro %}

{% macro epoch_ms_to_utc(ms) -%}
    make_timestamp(({{ ms }})::bigint * 1000)
{%- endmacro %}

{#
  Expected number of hours in a German local calendar day, from the EU rule
  (Directive 2000/84/EC): summer time starts on the last Sunday of March and
  ends on the last Sunday of October. This is computed from the calendar
  only, independent of the time zone database, so tests that use it are an
  independent check on the conversions above.
  DuckDB's dayofweek(): Sunday = 0.
#}
{% macro expected_hours_in_local_day(local_date) -%}
    case
        when month({{ local_date }}) = 3 and dayofweek({{ local_date }}) = 0
             and month({{ local_date }} + interval 7 day) = 4 then 23
        when month({{ local_date }}) = 10 and dayofweek({{ local_date }}) = 0
             and month({{ local_date }} + interval 7 day) = 11 then 25
        else 24
    end
{%- endmacro %}
