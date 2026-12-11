-- Generation cannot be negative for sources that cannot consume power.
-- dim_energy_source.can_be_negative is false for every SMARD generation
-- series, so any negative generation fails the build.
-- config is set here so the gate can attribute this test to a feed.
{{ config(tags=['feed_smard_generation']) }}

select f.*
from {{ ref('fct_electricity_hourly') }} as f
inner join {{ ref('dim_energy_source') }} as s using (energy_source_key)
where f.flow_type = 'generation'
  and f.energy_mwh < 0
  and not s.can_be_negative
