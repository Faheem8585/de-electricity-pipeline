-- Energy sources as SMARD reports them. grid_load (Netzlast) is SMARD's total
-- consumption series. It is a member here, with category 'load', so one fact
-- table can hold generation and consumption at the same grain.
select
    energy_source_key,
    name_en,
    name_de,
    category,
    is_renewable,
    is_variable_renewable,
    can_be_negative
from {{ ref('energy_sources') }}
