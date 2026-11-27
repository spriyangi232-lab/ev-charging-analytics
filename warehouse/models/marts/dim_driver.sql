-- Drivers (anonymous employee ids). A few drivers changed cars; the model they
-- used most is kept as their primary vehicle.
with f as (select * from {{ ref('fct_charging_sessions') }}),

model_rank as (
    select driver_id, vehicle_model,
           row_number() over (partition by driver_id order by count(*) desc, vehicle_model) as rk
    from f
    where vehicle_model is not null
    group by driver_id, vehicle_model
),

agg as (
    select
        driver_id,
        min(session_date)               as first_session_date,
        max(session_date)               as last_session_date,
        count(*)                        as sessions,
        round(sum(energy_kwh), 3)       as total_energy_kwh,
        count(distinct vehicle_model)   as vehicle_models_used,
        bool_or(era = 'free')           as active_free,
        bool_or(era = 'paid_pre_covid') as active_paid_pre_covid,
        bool_or(era = 'paid_covid')     as active_paid_covid
    from f
    group by driver_id
)

select
    a.driver_id,
    m.vehicle_model                   as primary_vehicle_model,
    coalesce(v.powertrain, 'Unknown') as powertrain,
    v.approx_battery_kwh,
    a.* exclude (driver_id)
from agg a
left join model_rank m on m.driver_id = a.driver_id and m.rk = 1
left join {{ ref('vehicle_models') }} v on v.vehicle_model = m.vehicle_model
