-- Fails for timestamps that are not on a multiple of `minutes` (for example 15).
{% test aligned_to_minutes(model, column_name, minutes) %}
select {{ column_name }}
from {{ model }}
where minute({{ column_name }}) % {{ minutes }} <> 0
   or second({{ column_name }}) <> 0
{% endtest %}
