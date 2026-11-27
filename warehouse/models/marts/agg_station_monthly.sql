-- Charger utilisation per month: the share of the working window
-- (workdays x 12 h) that a port spent actively charging. Plug-in time is only
-- recorded in the paid eras, so this is a lower bound on how long ports are occupied.
with workdays as (
    select year_month, count(*) filter (where is_workday) as workdays
    from {{ ref('dim_date') }}
    group by year_month
),

usage as (
    select strftime(session_date, '%Y-%m') as year_month, station_id,
           count(*)          as sessions,
           sum(energy_kwh)   as energy_kwh,
           sum(charge_hours) as charge_hours,
           sum(plug_hours)   as plug_hours
    from {{ ref('fct_charging_sessions') }}
    group by all
)

select
    u.year_month,
    u.station_id,
    s.station_group,
    u.sessions,
    round(u.energy_kwh, 3)   as energy_kwh,
    round(u.charge_hours, 3) as charge_hours,
    round(u.plug_hours, 3)   as plug_hours,
    w.workdays,
    round(u.charge_hours / nullif(w.workdays * {{ var('workday_hours') }}, 0), 4) as charge_utilisation
from usage u
join workdays w on w.year_month = u.year_month
join {{ ref('dim_station') }} s on s.station_id = u.station_id
