-- One row per day (zero-session days included) for trends and forecasting.
with daily as (
    select session_date,
           count(*)                   as sessions,
           count(distinct driver_id)  as active_drivers,
           count(distinct station_id) as stations_used,
           sum(energy_kwh)            as energy_kwh,
           avg(energy_kwh)            as avg_energy_kwh,
           avg(charge_hours)          as avg_charge_hours,
           sum(cost_usd)              as revenue_usd
    from {{ ref('fct_charging_sessions') }}
    group by session_date
),

peak as (
    select date_day,
           max(energy_kwh)        as peak_hour_kw,
           max(sessions_charging) as peak_concurrent_sessions
    from {{ ref('agg_hourly_load') }}
    group by date_day
)

select
    d.*,
    coalesce(x.sessions, 0)                 as sessions,
    coalesce(x.active_drivers, 0)           as active_drivers,
    coalesce(x.stations_used, 0)            as stations_used,
    round(coalesce(x.energy_kwh, 0), 3)     as energy_kwh,
    round(x.avg_energy_kwh, 3)              as avg_energy_kwh,
    round(x.avg_charge_hours, 3)            as avg_charge_hours,
    -- cost_usd is a notional $0.10/kWh; it was only billed in the paid eras
    round(case when d.era = 'free' then 0 else coalesce(x.revenue_usd, 0) end, 2) as revenue_usd,
    round(coalesce(p.peak_hour_kw, 0), 3)   as peak_hour_kw,
    coalesce(p.peak_concurrent_sessions, 0) as peak_concurrent_sessions
from {{ ref('dim_date') }} d
left join daily x on x.session_date = d.date_day
left join peak  p on p.date_day     = d.date_day
