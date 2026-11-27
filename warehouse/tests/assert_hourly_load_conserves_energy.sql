-- Spreading sessions over clock hours must not create or lose energy: the
-- hourly table must sum to the fact table within 0.01% (hourly values are
-- rounded to 4 decimals, which adds a few kWh of noise across ~40k hours).
with a as (select sum(energy_kwh) as kwh from {{ ref('fct_charging_sessions') }} where charge_hours > 0),
     b as (select sum(energy_kwh) as kwh from {{ ref('agg_hourly_load') }})
select a.kwh as fact_kwh, b.kwh as hourly_kwh
from a, b
where abs(a.kwh - b.kwh) / a.kwh > 0.0001
